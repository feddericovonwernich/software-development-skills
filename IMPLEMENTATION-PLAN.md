# Skills determinism — Implementation plan

My understanding is that you want me to act as the **technical lead and orchestrator of the implementation**, delegating most of the engineering work to lower-cost models running through Herdr, while retaining responsibility for architectural decisions, integration, verification, and quality control.

The objective is to implement the recommendations from our [skills determinism audit](docs/skills-determinism-audit.md), not simply produce another design document.

I propose treating this as a coordinated engineering project with six execution phases.

**Nothing has been launched yet.**

---

## 1. Operating model

I would remain the primary orchestrator throughout the implementation.

My responsibilities:

- Define architecture and implementation contracts.
- Decompose work into independently deliverable assignments.
- Launch and coordinate Herdr agents.
- Resolve dependencies and technical ambiguities.
- Inspect actual changes rather than trusting agent summaries.
- Execute verification gates.
- Route rejected work back for correction.
- Manage integration and maintain overall consistency.
- Escalate decisions to you only when necessary.

### Model allocation

I would use the model hierarchy already defined in [factory-models.json](bin/factory-models.json), subject to availability verification before launch.

| Role | Model | Responsibility |
|---|---|---|
| Main orchestrator | Current session | Architecture, coordination, integration, final verification |
| Technical lead | `gpt-6.1-terra` | Complex subsystem design and difficult implementation |
| Implementation worker | `gpt-6-luna` | Bounded coding assignments |
| Test author | `gpt-6-luna` | Regression cases, fixtures, acceptance tests |
| Documentation worker | `gpt-6-luna` | Skill simplification and documentation |
| Contextual reviewer | `gpt-6.1-terra` | Architectural consistency and correctness |
| Fresh reviewer | `gpt-6-luna` | Independent assessment against requirements |
| Escalation | `gpt-6.2-sol` | Difficult unresolved reasoning problems, when justified |

The default would be to use Luna wherever the assignment is sufficiently constrained.

I would avoid paying for stronger models to perform mechanical work while attempting to eliminate exactly that problem from the factory.

### Concurrency

I propose:

- Up to **four concurrent Herdr workers** on independent assignments.
- One accountable writer per file or subsystem.
- Separate reviewer sessions.
- No parallel modifications to shared contracts.
- No concurrent execution of conflicting filesystem or Git operations.
- No agent spawning additional agents independently.

```mermaid
flowchart TD
    U[You] --> O[Main orchestrator]

    O --> A[Architecture agent]
    O --> T[Test author]

    O --> W1[Implementation worker A]
    O --> W2[Implementation worker B]
    O --> W3[Implementation worker C]

    A --> G[Integration and verification]
    T --> G
    W1 --> G
    W2 --> G
    W3 --> G

    G --> R1[Contextual reviewer]
    G --> R2[Fresh reviewer]

    R1 --> D{Gate passed?}
    R2 --> D

    D -->|No| F[Targeted correction]
    F --> G

    D -->|Yes| N[Next phase]
```

These are logical roles, not permanently running agents. Workers would be created when needed and retired when their assignments are complete.

---

## 2. Target architecture

I recommend implementing a unified CLI called **`factory`**, while preserving and extending existing tooling.

```text
bin/
├── factory
├── factory-run-layout
├── factory-models.json
├── install-software-factory
├── start-software-factory
└── software-factory-omp

extensions/
└── factory-trace/

skills/
└── software-development/
```

The CLI would expose a consistent interface to deterministic capabilities without requiring a separate service or database.

### Technology choices

| Component | Technology |
|---|---|
| CLI and filesystem operations | Python |
| Existing runtime integration | Bun / TypeScript |
| Agent coordination | Herdr |
| Human-readable artifacts | Markdown |
| Machine-readable artifact fields | YAML frontmatter or existing structured records |
| CLI responses | JSON |
| Persistent project state | Existing project and run artifacts |
| Python testing | `unittest` |
| Extension testing | `bun test` |
| Observability | Existing Langfuse integration |

The exact internal module structure and YAML dependency choice would be settled during Phase 0, considering installer compatibility.

I would explicitly avoid introducing:

- A new workflow execution server.
- A database.
- A second orchestration framework.
- A new agent runtime.
- A parallel source of truth for factory state.
- Custom implementations of capabilities already provided by existing tooling.

### Architectural invariant

The implementation must distinguish three different results:

```json
{
  "structural_checks": "passed",
  "violations": [],
  "judgment_required": [
    "confirmation_scope",
    "acceptance_quality"
  ]
}
```

A successful deterministic validation must never implicitly become a semantic approval.

---

# 3. Execution roadmap

## Phase 0 — Foundation and baseline

**Objective:** Establish the contracts that allow lower-cost workers to implement independent features consistently.

This phase is important because it prevents multiple agents from independently inventing incompatible conventions.

### Assignments

| ID | Assignment | Model |
|---|---|---|
| F01 | Map current tooling, installation and runtime dependencies | Terra |
| F02 | Define CLI input, output, error and exit-code contracts | Terra |
| F03 | Define structured artifact fields and compatibility rules | Terra |
| F04 | Build representative test fixtures and baseline scenarios | Luna |
| F05 | Establish measurement baseline for current workflows | Luna |

### Deliverables

- Unified CLI entry point and extensible command structure.
- Consistent machine-readable responses.
- Error classification.
- Explicit distinction between validation and judgment.
- Artifact compatibility strategy.
- Test fixtures covering representative factory states.
- Installation and update integration.
- Baseline measurements where telemetry is available.

### Verification gate

- Existing repository checks pass.
- CLI can be installed in an isolated project.
- CLI behavior is consistent from source and installed locations.
- Existing project data is preserved.
- Existing skills remain operational.
- Shared contracts receive independent review.

No feature implementation relying on these contracts begins until they are stable.

---

## Phase 1 — Read-only deterministic capabilities

**Objective:** Remove repeated inspection and validation work without introducing mutation risks.

This should provide the first directly usable improvement.

### Parallel work packages

| ID | Assignment | Proposed interface |
|---|---|---|
| R01 | Project and lifecycle inspection | `factory project inspect` |
| R02 | Intake validation | `factory intake validate` |
| R03 | Ticket structure and readiness checks | `factory ticket validate` |
| R04 | Git repository and workspace inspection | `factory git inspect` |
| R05 | Planning and checkpoint validation | `factory git preflight` |
| R06 | Evidence integrity verification | `factory evidence verify` |
| R07 | Telemetry query, pagination and projection | `factory telemetry` |
| R08 | Architecture documentation validation | `factory docs validate` |
| R09 | Development-log context collection | Reuse Git inspection where sufficient |

Commands would be implemented where they provide real value, not simply to achieve a predetermined command count.

### Verification scenarios

- Missing or malformed project metadata.
- Invalid ticket IDs.
- Incorrect source intake links.
- Missing confirmation evidence.
- Structurally valid but semantically incomplete requirements.
- Invalid epic relationships.
- Separate planning and implementation repositories.
- Squash-merged planning changes.
- Missing and modified evidence.
- Symlink and path containment violations.
- Incomplete telemetry exports.
- Unknown telemetry costs.
- Missing architecture references.

### Exit criteria

- All read-only commands demonstrably leave project state unchanged.
- Known-invalid fixtures produce specific failures.
- Valid fixtures pass their structural checks.
- Semantic decisions remain explicitly unresolved.
- Telemetry extraction does not expose raw sensitive payloads.
- Existing functionality continues to pass its tests.

At this point we should have a usable deterministic inspection layer, even before introducing automated writes.

---

## Phase 2 — Deterministic artifact creation

**Objective:** Remove manual filesystem transactions, identifier allocation, template rendering, and repetitive artifact bookkeeping.

### Parallel work packages

| ID | Assignment | Proposed interface |
|---|---|---|
| W01 | Workspace bootstrap | `factory project init` |
| W02 | Intake identifier allocation | `factory intake create` |
| W03 | Epic and ticket allocation | `factory ticket create` |
| W04 | Legacy numbering migration | Shared allocator |
| W05 | Template rendering | Shared artifact writer |
| W06 | Producer provenance injection | Shared artifact writer |
| W07 | Atomic publication and failure recovery | Shared filesystem operations |
| W08 | Run and round creation | `factory run init`, `factory round create` |
| W09 | Assignment and dispatch creation | `factory dispatch prepare` |
| W10 | Immutable evidence capture | `factory evidence capture` |

Independent workers can implement separate feature areas, but all allocation operations must share one implementation, and all artifact creation operations must reuse the same publication guarantees.

### Critical verification scenarios

- Concurrent allocation attempts.
- Duplicate project keys.
- Existing destination directories.
- Broken and redirected symlinks.
- Conflicting reserved ticket types.
- Mixed legacy and modern numbering metadata.
- Interrupted publication.
- Counter failure after note creation.
- Partial scaffold creation.
- Existing user-owned files.
- Retrying an already published operation.
- Missing producer provenance.
- Historical artifact preservation.

### Exit criteria

- No silent overwrites.
- No duplicate identifiers under supported concurrent operation.
- No loss of existing project data.
- Failed operations preserve recoverable state.
- Allocation remains restricted to the authoritative coordinator.
- New artifacts receive correct producer provenance.
- Historical evidence is never rewritten.

I would assign stronger review to this phase because mistakes here can cause actual data loss rather than merely incorrect reporting.

---

## Phase 3 — Workflow and review enforcement

**Objective:** Extract the mechanical responsibilities currently embedded in the shared SDLC workflow.

This is the most strategically important phase.

### Parallel work packages

| ID | Assignment | Proposed interface |
|---|---|---|
| G01 | Handoff identity and structure | `factory handoff validate` |
| G02 | Review bindings and expected seats | `factory review check` |
| G03 | Gate prerequisites | `factory gate check` |
| G04 | Ticket status transitions | `factory ticket transition` |
| G05 | Retry and escalation accounting | `factory retry inspect` |
| G06 | Closure validation | `factory closure check` |
| G07 | Run inspection and restoration | `factory run inspect` |
| G08 | Resume reconciliation | `factory run resume-check` |
| G09 | Evidence-to-approval impact reporting | Existing review and evidence commands |

### Workflow coverage

All currently supported delivery paths must remain supported:

- Light delivery.
- Full delivery.
- Staged test-first delivery.
- Integration checklists.
- Architecture drift.
- Test correction.
- Blocked delivery.
- Interrupted and resumed delivery.
- External replay and verification.

### Example validation matrix

| Scenario | Required result |
|---|---|
| Full review with only Reviewer A | Reject advancement |
| Both approvals reference different bindings | Reject advancement |
| `COMPLETE` with `REQUEST_CHANGES` | Completed rejection, not approval |
| Worker reports success without original evidence | Reject handoff |
| Artifact changes after approval | Report affected bindings |
| Two equivalent stalls | Prevent equivalent redispatch |
| Second upgrade for the same unresolved prerequisite | Reject escalation |
| Unknown external effects | Preserve applicable hold |
| Ticket verified but PR unpublished | Allow eligible local completion |
| Historical evidence changed | Stop affected gate |

### Exit criteria

- Every mechanical gate has executable tests.
- Invalid review combinations cannot advance.
- The existing reviewer independence requirements remain intact.
- A digest match is never treated as proof of authorship or substantive correctness.
- A retry cannot silently reset escalation limits.
- Workflow enforcement passes independent review against the current shared workflow.

This is where we begin removing substantial portions of procedural reasoning from the orchestration agents.

---

## Phase 4 — Factory coordination and Herdr integration

**Objective:** Move scheduling bookkeeping and runtime coordination into deterministic operations.

### Parallel work packages

| ID | Assignment | Proposed interface |
|---|---|---|
| C01 | Dependency eligibility | `factory schedule candidates` |
| C02 | Explicit write conflicts | `factory schedule conflicts` |
| C03 | Concurrency and occupied-slot accounting | `factory schedule inspect` |
| C04 | Assignment reconciliation | `factory assignment reconcile` |
| C05 | Question and answer sequencing | Factory handoff operations |
| C06 | Herdr dispatch simplification | Existing OMP extension |
| C07 | Launch claims and recovery | Existing runtime integration |
| C08 | Unresolved external-effect holds | Scheduling and run records |
| C09 | Feedback identity and collection | `factory feedback collect` |
| C10 | Feedback structural validation | `factory feedback validate` |

### Scheduling boundary

The deterministic scheduler will identify:

- Eligible tickets.
- Unsatisfied dependencies.
- Known write conflicts.
- Occupied capacity.
- Unresolved holds.
- Explicit authorization requirements.

It will **not** independently determine:

- Which business outcome matters most.
- Whether two apparently separate behaviors are actually independent.
- Whether uncertain external effects have been safely reconciled.
- Whether a user intended to authorize a new operation.

### Verification scenarios

- Multiple eligible tickets.
- Conflicting writable paths.
- Shared external resources.
- Missing dependency evidence.
- Process-improvement tickets marked Ready.
- Exited workers with unresolved effects.
- Ambiguous worker startup.
- Duplicate submission attempts.
- Lost contextual reviewer sessions.
- Fresh reviewer replacement.
- Resumed factory ownership.
- Stale factory indexes.

### Exit criteria

- Existing Herdr launch and trace propagation functionality remains operational.
- Verified assignment records can supply mechanical dispatch parameters.
- No duplicate live writers are introduced.
- Recovery does not manufacture approvals.
- Scheduling does not overrun configured concurrency.
- Uncertain work remains held without unnecessarily blocking unrelated work.

---

## Phase 5 — Skill simplification and migration

**Objective:** Realize the actual token and reasoning savings.

Building a CLI without simplifying the skills would leave much of the original problem untouched.

For every completed deterministic extraction, we will replace the corresponding procedural instructions with concise invocation and interpretation guidance.

### Migration matrix

| Skill | Planned change |
|---|---|
| `project-workspace-bootstrap` | Replace filesystem algorithms with bootstrap commands |
| `socratic-requirements-intake` | Replace numbering, rendering and structural checks |
| `project-architecture-design` | Replace document discovery and structural validation |
| `git-workspace-delivery` | Replace repetitive Git inspection and mechanical policy checks |
| `development-log-maintenance` | Reuse context collection; retain narrative judgment |
| `sdlc-orchestrator` | Replace mechanical handoff, evidence, retry and gate procedures |
| `sdlc-herdr-orchestrator` | Replace low-level dispatch assembly and runtime bookkeeping |
| `software-factory-orchestrator` | Replace scheduling and reconciliation calculations |
| `analyzing-factory-telemetry` | Replace query construction, pagination and data processing |

### Example transformation

**Before:**

> Read the original dispatch, compare its assignment identity and attempt against the round record, calculate the SHA-256 of the original outcome, verify the referenced evidence, compare the review bindings, and determine whether the required reviewer seats have approved the same artifact.

**After:**

> Run `factory handoff validate` and `factory review check`. Resolve reported violations before advancing. Independently assess whether the evidence proves the intended behavior and whether the review decision remains applicable.

The second version leaves meaningful judgment with the model and moves mechanical consistency enforcement into software.

### Exit criteria

- All nine skills reviewed against implemented functionality.
- No instructions reference nonexistent commands.
- No duplicate procedural implementations remain unnecessarily.
- The shared SDLC workflow remains the canonical workflow policy.
- Existing safeguards and exception-handling rules remain explicit.
- Installation and upgrade paths work with the new assets.
- A fresh OMP session discovers the migrated skills and can use their tools.

I would perform incremental skill cutovers as individual capabilities become stable, with Phase 5 serving as the comprehensive consistency pass.

---

# 4. Verification methodology

I propose a test-first, evidence-based cycle for every substantial work package.

```mermaid
flowchart TD
    A[Define acceptance contract] --> B[Independent test author]
    B --> C[Orchestrator verifies baseline]
    C --> D[Implementation worker]
    D --> E[Orchestrator executes checks]
    E --> F{Checks pass?}

    F -->|No| G[Targeted fix assignment]
    G --> E

    F -->|Yes| H[Independent review]
    H --> I{Approved?}

    I -->|No| G
    I -->|Yes| J[Integration verification]
    J --> K[Accept work package]
```

### Verification ownership

Agents will write implementation and tests within their assigned scope.

**I will execute the verification gates myself.** An implementation agent claiming that its work is complete will not be considered sufficient evidence.

Each assignment will have:

- Explicit objective.
- Approved inputs.
- Allowed files.
- Forbidden modifications.
- Acceptance criteria.
- Expected deliverables.
- Evidence requirements.
- Stop conditions.

### Existing regression checks

I will preserve and run the repository's relevant existing checks:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s tests -p 'test_factory_install.py'

PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s tests -p 'test_software_factory_omp.py'

PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s tests -p 'test_factory_run_layout.py'

bash -n bin/start-software-factory
bash -n bin/software-factory-omp
```

And the extension checks:

```bash
cd extensions/factory-trace

bun test worker.test.ts ticket.test.ts \
  records.test.ts continuation.test.ts report.test.ts
```

Plus new targeted tests for every extracted capability.

### Additional integration verification

I would use disposable projects and worktrees to exercise:

1. Fresh factory installation.
2. Existing factory upgrade.
3. New project bootstrap.
4. Requirements and ticket creation.
5. Light delivery.
6. Full delivery.
7. Rejected review and correction.
8. Interrupted delivery and resume.
9. Parallel ticket scheduling.
10. External-effect uncertainty using a controlled test target.
11. Telemetry extraction.
12. Final closure.

No real project data should be used as a destructive test fixture.

---

# 5. Agent failure and escalation policy

Lower-cost models are beneficial only if their mistakes do not create uncontrolled rework.

I propose this policy:

| Situation | Action |
|---|---|
| First implementation failure | Return specific evidence and request correction |
| Deterministic setup failure | Resolve the setup rather than escalate the model |
| Two consecutive failures on the same prerequisite | Stop equivalent retries and diagnose |
| Reasoning limitation | One targeted escalation to a stronger model |
| Ambiguous agent submission | Inspect the existing worker and artifacts before retrying |
| Conflicting architectural interpretations | I adjudicate against the approved contract |
| Missing authorization | Ask you |
| Potential data loss | Stop affected work |
| Independent assignment unaffected by a blocker | Continue |

I would not continuously launch higher-cost models in response to every failed test.

The goal is to distinguish poor assignment design, environmental problems, implementation defects, and genuine reasoning limitations.

---

# 6. Git and workspace strategy

I inspected the repository state:

- Current branch: `main`.
- Working tree: clean.
- Local `main` is one commit ahead of its tracked upstream.
- That commit is our audit, `65af56d`.
- The remote `main` branch is protected.
- The current session is running inside Herdr.

I recommend:

- Create a dedicated implementation branch from the agreed audit revision.
- Use a dedicated implementation worktree.
- Keep concurrent worker scopes disjoint.
- Preserve the existing audit commit.
- Record one focused commit after each verified phase, if authorized.
- Keep orchestration evidence under ignored `.sdlc/orchestrations/` paths.
- Publish through a PR rather than modifying protected `main` directly.

The implementation agents would not independently commit, push, open PRs, or merge.

---

# 7. Measuring whether the implementation succeeded

I want the project to finish with evidence that we actually improved the factory, rather than simply added a CLI.

### Proposed success targets

These are proposed engineering targets, not measured predictions.

| Metric | Target |
|---|---:|
| Reduction in procedural skill content | 35–50% |
| Reduction in orchestration input tokens on comparable runs | 30–50% |
| Reduction in mechanical tool calls | 40–60% |
| Reduction in orchestration cost on comparable runs | 25–40% |
| Existing supported workflow paths preserved | 100% |
| Required review gates preserved | 100% |
| Existing regression checks passing | 100% |
| Unauthorized state transitions in controlled tests | 0 |
| Lost or overwritten existing artifacts in controlled tests | 0 |

The efficiency targets are directional. I would not weaken correctness to meet them.

Where possible, we will compare equivalent workflows before and after extraction using Langfuse, controlling for:

- Model selection.
- Ticket complexity.
- Light versus full delivery.
- Number of retries.
- Review corrections.
- Initial versus resumed execution.

If comparable telemetry is unavailable, I will explicitly distinguish measured improvements from estimates.

---

# 8. Expected final deliverables

At completion, I expect the repository to contain:

1. **A unified deterministic CLI** integrated into the existing installer.
2. **Reusable project, intake, and ticket operations.**
3. **An authoritative identifier allocator.**
4. **Structured artifact creation and validation.**
5. **Executable review and evidence integrity checks.**
6. **Workflow and scheduling enforcement utilities.**
7. **Simplified Herdr runtime dispatch.**
8. **Safe telemetry extraction and reporting.**
9. **All nine skills updated to use the resulting capabilities.**
10. **Automated regression and integration coverage.**
11. **Updated usage and installation documentation.**
12. **A final comparison against the original audit**, including measured results, remaining judgment-dependent responsibilities, and any justified exceptions.

---

# 9. Intent alignment

Before launching, I want to confirm four decisions with you.

| Decision | My recommendation |
|---|---|
| **Scope** | Implement the entire audit roadmap, including P0–P3, avoiding unnecessary abstractions |
| **Execution autonomy** | Let me proceed through all six phases autonomously, stopping only for genuine blockers or decisions requiring your authority |
| **Model strategy** | Luna by default, Terra for complex work and review, Sol only for justified escalation |
| **Git authorization** | Dedicated implementation branch and worktree, local commits after green phases, push and PR creation at completion, no merge |

I also recommend that I maintain a persistent implementation plan and execution ledger so the project can survive context compaction, interruption, and session resumption without losing progress.

**The ultimate acceptance criterion is that a less expensive model can operate the resulting factory reliably because the software now handles the mechanical complexity that previously required a more capable model.**

Is this aligned with your intent?
