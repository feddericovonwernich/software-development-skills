# Shared SDLC Workflow

This is the canonical workflow for `sdlc-orchestrator` and `sdlc-herdr-orchestrator`. Both entry points must follow this document and its linked templates and references without overriding its gates or handoff contract.

## Overview

Use this skill to implement tickets after requirements intake is confirmed and tickets are `Ready` under `obsidian-vault/tickets-system/<project>/tickets/`.

This skill owns ticket delivery status, architecture handoff, verification, review, and closure. It must follow:

- `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/OBSIDIAN-USAGE.md`
- `skills/software-development/project-architecture-design/SKILL.md`
- `skills/software-development/development-log-maintenance/SKILL.md`

Core principle:

> No author approves their own work. Independent reviewers do not modify the work under review. A non-reviewer applies requested fixes; approval applies only to the artifact and evidence actually reviewed.

## When to Use

Do not use when:

- Intake is unconfirmed or tickets are still `Draft`.
- Requirements lack testable Gherkin scenarios.
- The task is a throwaway spike.
- The user explicitly asks to bypass TDD or reviews.

## Canonical Ticket Statuses

Allowed ticket/epic statuses are:

- `Draft`
- `Ready`
- `In Progress`
- `Blocked`
- `Done`
- `Cancelled`

`Blocked` is canonical. Use it when work cannot safely advance because of missing decisions, failing external dependency, unavailable credential/environment, unresolved behavior question, or rejected gate that needs user/project decision.

Status update rules:

1. Frontmatter `status` is canonical.
2. Body line `Status (must match frontmatter `status`): ...` must mirror frontmatter exactly.
3. The orchestrator updates both locations in the same edit.
4. Do not invent extra statuses such as `Architecture Ready`, `Needs Review`, or `QA`. Represent those as checklists, review ledger entries, or report states.

## Required Context Load

Before acting, inspect:

1. `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md`
2. `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`
3. `obsidian-vault/tickets-system/OBSIDIAN-USAGE.md`
4. `obsidian-vault/tickets-system/templates/ticket-template.md`
5. Target project `obsidian-vault/tickets-system/<project>/project.md`
6. Target tickets under `obsidian-vault/tickets-system/<project>/tickets/`
7. Related epics under `obsidian-vault/tickets-system/<project>/epics/`
8. Existing docs under `obsidian-vault/docs/<project>/`
9. [Application lifecycle policy](../socratic-requirements-intake/references/application-lifecycle-policy.md), including the stage, core outcome and operating boundaries recorded in the project note and confirmed intake.

If the stage is missing, request it through the user-facing coordinator before planning or delivery; never assume POC. Apply the policy to findings and blockers, and include the current stage, outcome, boundaries and policy reference in every worker and reviewer dispatch. Preserve fresh-reviewer input restrictions and continue independent work when a concern blocks only part of the scope.

## Ticket Intake Gate

For each ticket, parse and verify:

- YAML frontmatter `entity: ticket`.
- YAML frontmatter `status: Ready` unless resuming `In Progress` or `Blocked` work.
- Body `Ticket ID` matches filename stem ID.
- Body status matches frontmatter status.
- `User Story` includes actor + behavior + outcome.
- `Constraints/Assumptions` are explicit.
- `Acceptance Criteria (Gherkin)` includes happy path and edge/failure/constraint scenario.
- `Traceability Mode` is `Epic-Linked` or `Standalone`.
- Epic-linked tickets have frontmatter `epic:` and `Parent Epic Note`.
- The ticket links back to the source intake. Open it and verify it is `Confirmed` with recorded user confirmation evidence for the scope being delivered; a `Ready` label alone is not evidence.
- Definition of Ready checklist is complete before moving from `Ready` to `In Progress`.
- Scope and ownership identify a coherent delivery outcome, owned behaviors, exclusions, concrete dependency evidence and verification; compare relevant sibling tickets and the current implementation for duplicate ownership. An integration checklist is not an implementation assignment.
- For unstarted delivery, verify the linked confirmed Demo contract, exactly one named replay owner for the increment, and whether this ticket owns replay or provides named prerequisite evidence. Verify that the approved verification target permits replay at the required gate without bypassing deployment authorization. Preserve already-started scope on resume; do not claim a demonstrated increment without replay evidence. Include the approved contract reference and boundaries in the applicable worker and review inputs.
- Exclude `PI` type-code and `queue: process-improvement` tickets from normal scheduling, even when `Ready`, unless the user explicitly requests process-improvement work and all ordinary intake and readiness gates pass.

If a ticket fails readiness, set it to `Blocked` only if orchestration had already started or the user explicitly wants it tracked as blocked. Otherwise leave it as `Draft`/`Ready` and report the readiness gap.

## Risk and Capability Preflight

At initial routing, choose **light** only for a single confirmed, `Ready`, standalone ticket whose change is local and reversible and does not alter shared interfaces, permissions, sensitive data, or persistence/migrations. Deployment changes require **full**, with one narrow exception: the ticket owns replay and its deployment change only packages or configures the confirmed disposable private preview, with trusted participants, synthetic data, no public exposure, no production credentials or state, and no shared deployment changes. Establish every light condition before using the exception; a POC label or deadline is not evidence. Use **full** otherwise. On resume, recover the recorded path and recheck scope and risk; `In Progress` or a resolved `Blocked` status alone does not disqualify light. Use full if prior light eligibility cannot be established.

Before changing ticket state, establish authorized write access to the affected checkout and project artifacts, the ability to run required checks, and staffing for the selected path. Authors, fixers, and reviewers can be assigned to capable people or agents; do not assume delegation tools. Full needs an implementer distinct from the orchestrator and two distinct reviewers (contextual and fresh) at each gate, neither an author of the reviewed artifact. Record each reviewer's identity, role, verdict, and evidence. Self-review, an unstaffed role, or a missing verdict never counts as approval.

Confirm workers can read the exact dispatched revisions and write their assigned outcome and work paths, that the run directory is ignored, and that the orchestrator can inspect actual changes (including ignored run files), attribute writes and retain immutable evidence. On full, confirm Reviewer B can start with fresh context. Use runtime file/tool restrictions where available; otherwise the dispatch is an instruction, not a sandbox. If isolation or attribution cannot be established well enough to validate the gate, treat it as a missing capability.

If light work reveals higher risk, stop, record the switch to full and repeat preflight. Preserve the in-flight diff. If production changes already exist, use an isolated pre-change revision for architecture and RED verification. Obtain both reviewers' approval at the architecture and test gates before reapplying or revising the preserved implementation, verifying GREEN, and proceeding to code and documentation review. If the baseline or staffing is unavailable after start, use the Blocked Gate.

Before changing ticket state, use [git-workspace-delivery](../git-workspace-delivery/SKILL.md) to verify versioned intake and any required merged planning PR, prepare the dedicated work branch, and record separate authorization for commits, push, and PR creation. Its checkpoint and publishing rules apply to both paths.

If a required capability is missing before start, report the gap and leave the ticket unchanged. If lost after start, use the Blocked Gate and record what evidence is missing. If write access itself is lost, report that `Blocked` could not be persisted and who must record it. Resume a blocked ticket only after the blocker is resolved and preflight passes again.

Use the evidence timing in the [architecture handoff](../project-architecture-design/SKILL.md#step-9-link-tickets-to-docs-not-docs-into-tickets-system). Do not treat a proof that needs the implementation as missing preflight evidence when the contract and safe fallback are clear. Require acceptance evidence before Done for the ticket that owns it. Independently, do not use real credentials, real data or other sensitive capabilities before their required safeguards pass. Accepted production-hardening tickets do not block the POC; do not waive existing review gates or change scope to get a passing result.

### Sequence proof and verification

For each requirement and check, record in the existing brief or staged test plan the earliest milestone it must block, why, and the smallest observation that proves it. At the first controlled functional milestone, demonstrate the smallest real user-visible behavior through its actual boundary, including any negative case or safeguard needed to make that proof safe and meaningful. Only sequence more complex security, reliability, recovery, consistency, migration or operational checks afterward when the controlled proof does not depend on them. If there is no safe isolated route, verify the necessary safeguard first. A reviewer asking for an earlier gate must name the concrete harm or false conclusion that would otherwise be possible.

Label assignments and reviews by purpose: **functional proof**, **operational verification**, or **harness preflight**. For a plan or cumulative review covering multiple purposes, label the constituent checks without splitting the decision or adding a seat. Report functional proof separately from remaining enablement and closure blockers in the existing checkpoint. These labels are not ticket statuses, proof of acceptance, or permission to enable a capability. Outside its authorized controlled proof, keep the capability disabled until required safeguards and enablement approvals pass. Preserve exact-revision evidence, all required independent reviews and replay before `Done`.

Use the [application lifecycle policy](../socratic-requirements-intake/references/application-lifecycle-policy.md#decide-before-expanding-design) for genuinely out-of-scope work. For each distinct complex non-functional item safe to defer, route it to the single authoritative ticket coordinator. From the project root, use `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md` (Allocating Epic and Ticket Numbers) and `obsidian-vault/tickets-system/templates/ticket-template.md`. In the same serialized operation as allocation, the coordinator checks the authoritative checkout for equivalent scope and reuses a matching ticket rather than allocating a duplicate. Use Tech Debt for hardening or the appropriate existing work type for a deferred capability. Record the source ticket, deferred scope, limitation and risk, available sanitized evidence, accountable owner, and target lifecycle stage or concrete revisit trigger. If the coordinator or authoritative state is unavailable or uncertain, preserve and report an unnumbered draft without issuing an ID. Do not move an explicit acceptance requirement or a safeguard needed for the current operating scope to a follow-up.

### Execution boundary check

Before sending an artifact to review, verify the cheapest permitted path to its intended boundary. For a new or changed execution boundary, exercise the actual launcher with the intended runtime identity, permissions, mounts and dependency path; use a harmless payload if needed. Capture what actually loaded (including the built entry point, production and test revisions or digests, and relevant dependencies or fixtures), and retain output outside anything that teardown will remove. Bind the capture and output to the reviewed artifact. Reuse a recorded preflight only while the relevant inputs and execution conditions match. An established, unchanged harness needs no separate assignment or round; its ordinary targeted check can establish the boundary.

Record setup separately from behavior in the assigned outcome. Mark setup **passed**, **setup failed**, or **not run**. A wrong runtime, missing prerequisite migration, or mismatch between loaded inputs and the expected binding is **setup failed**: behavior is **not run** for that binding, even if a command returned zero. Repair setup and rerun before sending the affected proof to behavior review. If a migration is itself under test, judge the result by the intended assertion reached through the real migration boundary. A plan-only review checks the plan, not execution proof.

Record behavior as **behavioral RED** only when the exact pre-change baseline reaches the intended boundary and fails the expected assertion for the expected reason; **behavior passed** only when it exercises and passes the intended assertion; otherwise record **not run** if no valid assertion was reached, or the actual unexpected failure without claiming RED. A negative check that passes because the feature never started proves nothing about its behavior. Preflight success is neither a behavior result nor execution clearance, approval, or authority to cause an external effect.

If the exact approved predecessor already has the behavior, record the passing check as prerequisite or supplemental evidence, not RED. This cannot substitute for RED required for new behavior, or for final verification on the delivered revision. If the baseline cannot expose the intended new behavior, correct the staged plan (or use a broader real boundary that can expose it) before affected production work; do not force RED.

### External verification and replay

Verify authorized offline work independently of external replay. Passing offline acceptance, execution preflight, or a review does not authorize a real effect or replace required replay. The assigned replay owner runs it directly if authorized, or assigns it to an explicitly authorized verifier, within the approved target, exposure and effect scope. Apply this check to effects of verification setup and cleanup as well as the replay itself.

Before a real effect, verify readiness using checks that do not cause the effect. In the existing run record, bind the authorized action and target, exact tested revision or immutable artifact, and a durable correlation identity that can match the attempt to target observations. Record what will distinguish **not started**, **success**, **failure**, and **unknown**, which independent evidence is required, and where to retain it outside teardown. Do not submit if authority, safe readiness, or the ability to correlate and observe the attempt cannot be established.

In a factory run, the ticket orchestrator publishes the pinned attempt record and its conflict scope through the existing factory handoff before the assigned actor can submit. Wait for the factory to acknowledge the scheduling hold for that exact attempt. This acknowledgment is not effect authorization. Until resolved, the hold follows the attempt across turns, exits and replacements.

For implementation replay, finish and validate the original offline outcome before preparing the replay against its exact artifact. If delegated, use the existing verifier dispatch and outcome: bind the artifact, authorized scope, pinned attempt and, in a factory run, the matching acknowledgment in the dispatch before sending it. If running directly, retain the bound replay evidence in the run record. Bind the offline outcome and replay evidence to the same existing review gate without rewriting originals.

Capture required evidence from the target or another independent source before teardown. Bind it to the correlation identity, target and exact tested revision, and retain originals by path and digest. A timeout, missing or conflicting observation, or a launcher receipt alone is not proof of non-execution or success. Record **unknown** when available evidence cannot establish the effect. Even an observed failure can have partial effects.

When effects are uncertain, immediately hold retries and conflicting operations, including setup or cleanup in the same turn. Recover that hold from the attempt record on resume. Reconcile the effects and their scope before proceeding; if reconciliation is impossible, proceed only with a recorded authorized safe disposition that explicitly covers the proposed action and the uncertainty. A disposition is not evidence of successful replay and cannot waive required proof. Already authorized work with independent effects and write scope can continue. Keep replay-dependent acceptance and `Done` open until the existing gate accepts the required evidence for the exact delivered revision.

## Integration checklist path

For an integration checklist, use this verification-only path instead of the light or full implementation milestones. Apply the same intake, versioned planning, Git authorization, evidence binding, independent review and ticket-status rules. Preflight staffing requires the orchestrator and independent reviewers for the selected light or full risk path, but no implementation author; do not dispatch an implementer for behavior owned by delivery tickets.

The assigned ticket orchestrator owns collection, verification and closure. Before starting, map each required acceptance behavior to its delivery owner and current evidence or an explicitly accepted deferral. Check dependencies against their actual evidence and integrated revision; a `Done` label alone is not proof. If required evidence or the integrated revision is unavailable, leave an unstarted checklist unchanged and report what is missing. Continue independent work.

After normal preflight, record the run and move `Ready` to `In Progress`. Collect bound source requirements, delivery outcomes and the current integrated revision; run the checklist's end-to-end verification against that revision where required. Record actual commands and results and a criterion-to-evidence map in the final verification report. Controlled or partial proof is not a substitute for required real integration evidence. Identify an accepted deferral explicitly, not as verified.

If this checklist owns the Demo contract replay, follow [external verification and replay](#external-verification-and-replay) on the approved target and give its bound evidence to the checklist reviewers; include it in the final verification report.

Dispatch independent reviewers, not the evidence author, with the bound current requirements, integrated artifact and evidence using the existing dispatch and review-verdict contracts: one on light, contextual and fresh reviewers on full. Require all applicable approvals of the exact criterion map, evidence and revision. On rejection or a stale binding, retain originals, correct or rerun the evidence and obtain a new review. If required proof is missing after start and cannot be recovered within the run, use the Blocked Gate; do not mark Done.

After current independent approval and successful required checks, link evidence and verdict from the final verification report and move the checklist to `Done`, synchronizing frontmatter and body. Apply existing closure, feedback and separately authorized Git handoff rules. This path authorizes no product implementation, fabricated RED or safety waiver.

## File Handoff Contract

The dispatch and the assigned author's original outcome are the only inter-agent work handoff. The orchestrator owns dispatches, the brief, the ledger index, closure and ticket status; on full it does not implement production code. Workers may write only their own outcome, their own assigned feedback file and explicitly authorized work/evidence paths. Reviewers may write only their own verdict and their own assigned feedback file, never the artifact, evidence, ticket, ledger or another participant's output. Feedback is separate from review inputs and is not an approval or work handoff. Only non-reviewers fix rejected work; no one approves their own work.
If implementation reveals substantial work owned by another ticket or outside the approved scope, preserve existing work and stop only the affected work. Check existing ownership; propose a transfer, dependency or split and continue independent in-scope work. Apply the lifecycle policy to deferrable concerns. Ask the user-facing coordinator when an agreed outcome or boundary would change; retain all existing approval, review, versioning and safety gates.

Use the [run layout contract](references/run-layout.md) to pin or open the delivery root and resolve round and attempt paths. Verify required retained originals by recorded root, path and expected SHA-256; stop the affected gate on missing or changed evidence. Factory scheduling and feedback are not delivery evidence.


### Bind the reviewed content

- Bind artifacts and inputs to a full commit SHA only when that commit contains the exact scoped content. Otherwise retain the exact scoped diff against the identified base and immutable file snapshots as needed to reconstruct the reviewed content, including relevant untracked inputs and deletions. Record paths and content digests for those captures and for uncommitted check output. A branch name, live path, or claim that a command passed is not evidence.
- Bind each verdict to one named decision and the exact requirements, artifact, and evidence it considered. After a material change, record what changed, which decisions depend on it, and which approvals are retained or must be renewed, with the reason and original round/verdict links. Preserve originals; mark only affected rounds superseded and link their replacements. Retain an approval only if its decision, scope, and exact reviewed inputs still match. A new checkpoint that preserves those inputs does not invalidate approval; link its SHA without replacing the binding.

### Dispatch, receive, validate

On traced Herdr runs, follow the [factory telemetry v1 contract](references/telemetry.md): emit the expected review pair before dispatch, record only validated handoffs and findings, and supply the context audit manifest separately from reviewer inputs. Do not use telemetry as evidence to advance the gate.

1. Use the [dispatch template](templates/agent-dispatch.md) at the exact role/seat attempt path returned by the layout helper. Record the assignment key, attempt, expected binding and outcome or verdict destination in [round.md](templates/round.md) before submitting. Include writer, acceptance criteria, scope, inputs and versions, checks, stop conditions and exact output. The prompt points to the dispatch; it does not restate earlier results. Parallel seats have separate assignments and writable paths.
2. Before dispatch, record the baseline of source/tracked state and relevant untracked files and assigned ignored paths (including expected outcome/evidence locations and protected run records). Use observed edits or attributable action records and compare actual paths and content to that baseline on receipt; a tracked diff alone misses ignored output. Distinguish pre-existing or concurrent edits by others; serialize assignments or isolate work if writes would otherwise be ambiguous. Do not accept an assignment with unauthorized or unattributable changes; preserve unrelated work.
3. The assigned author writes the file using the dispatched template and replies with only its path and status. Open the expected file and verify the actual writer, assignment ID, allowed edits, required fields, exact/current artifact and evidence bindings, and the referenced files and check results. Status is `COMPLETE` or `BLOCKED`; review files also say `APPROVED`, `REQUEST_CHANGES`, or `BLOCKED`. `COMPLETE` with `REQUEST_CHANGES` is a valid rejection, not an approval. Advance only with all required independent approvals for the current binding.
   Before accepting a verdict as validated, match its decision, criteria and exact requirements, artifact and evidence bindings against the review dispatch and round record. For `APPROVED`, the approved content must name that same decision and binding. A different decision or stale binding is an invalid handoff, even when the verdict file's digest matches; it cannot satisfy the gate.
4. Link validated originals with expected digests in the round record, and index the round from the brief and ledger. Pass the required originals unchanged as versioned inputs. Do not rewrite outcomes or recover them from chat. An invalid or missing handoff leaves the gate open. Reconcile the original and worker state before issuing another prompt; repair missing index links when the original is valid and pause when submission is ambiguous. A confirmed retry uses a new attempt and path, preserving originals. A corrected artifact/evidence binding gets a new round. Route a valid `BLOCKED` as written and use the Blocked Gate for durable impediments.

### Retry routing and bounded model escalation

Reconcile ambiguous submission or effects before retrying. After two consecutive attempts stall on the same unresolved prerequisite, stop equivalent dispatches, even if the assignment, worker name, or round would change. In the existing brief or round record, link those attempts and record the prerequisite, last verified behavior (or none), and next materially different action with one falsifiable result. Consolidate the fixes, change the boundary safely, or escalate the specific missing capability or decision through the existing route. The threshold alone does not change ticket status or require contacting the owner. Continue already authorized work with independent effects and write scope.

Diagnose before changing models. Repair deterministic setup failures directly; route missing authority, unavailable capabilities and unknown external effects to their existing authorization, capability or reconciliation path. A stronger model is an option only after valid inputs and a runnable boundary are established and the repeated failure is reasoning, diagnosis or orchestration. The ticket orchestrator may authorize a worker upgrade within approved model and cost policy; only the global factory orchestrator may upgrade a ticket orchestrator. Model choice grants no new permissions. If an eligible model or verifiable selection mechanism is unavailable, record the limitation and choose another safe strategy without silent fallback.

Allow one targeted upgraded attempt per unresolved prerequisite; preserve the count across resume, replacement and model changes. Check existing retry records, then bind the upgrade to the prerequisite and exact assignment and attempt in the existing record before submitting it. Record the authorizer and policy or decision, prior and intended model, reason and one falsifiable expected result. Dispatch the objective, exact bound inputs and only prior observations allowed for that seat. Record the verified actual model and disposition as they are established; an ambiguous submission holds the upgrade slot until reconciled. Preserve prior originals, author/model attribution and review bindings. If the upgraded attempt yields no new evidence or viable approach, stop model escalation and revisit the boundary, scope or dependency.

Use the runtime's supported selection mechanism. After the current turn settles, prefer switching the existing session if context reuse is allowed and the exact model can be verified before assigning the next turn. Otherwise use a fresh seat with the prior actor unable to act, and verify the exact model before that seat can execute the assignment. Never run duplicate live seats or pass protected history to a fresh reviewer. Preserve role, authorization, handoff and continuity rules; a model change applies only to subsequent work.

### Pre-review handoff check

Before launching or continuing any review seat, check its dispatch, input bindings and exact verdict destination against the recorded round and seat attempt. For delegated work, compare the upstream dispatch and original outcome against the recorded assignment: verify the actual author and attributable allowed writes, assignment and attempt, exact expected paths and binding. For evidence produced directly by the orchestrator (for example, an integration checklist), verify the recorded evidence and its provenance and exact binding without requiring a worker dispatch or outcome.

In both cases verify completeness of the evidence required for the decision. For retained files use the [layout verifier](references/run-layout.md#follow-and-verify-originals) against the recorded root and expected SHA-256; for versioned sources verify the exact scoped revision. On first receipt, validate an original against its recorded source before retaining its digest. A matching digest alone does not prove authorship, completeness, or correctness.

Apply the [execution boundary check](#execution-boundary-check) where execution evidence is required, and inspect each seat's exact input packet, including transitive links and attachments under [review and fix routing](#review-and-fix-routing). On a missing, stale, misattributed, incomplete, or disallowed input, keep the affected review open without submitting it. Route the gap to the responsible author or prepare a clean version-bound packet as applicable; never ask reviewers to recover or repair the handoff.

### Process feedback

Every participant, including the orchestrator, architects, authors, fixers and reviewers, has a unique ticket-scoped assignment ID and single-writer feedback file `<feedback-root>/<assignment-id>.md`. The ID includes the ticket ID and the dispatch assignment key, so parallel tickets cannot collide. A factory parent passes the shared absolute feedback root `<planning-checkout>/.sdlc/orchestrations/<run-id>/feedback/` to each child; a standalone orchestrator uses its own absolute run-root `feedback/` directory. Each dispatch authorizes the exact absolute assigned file in addition to the original outcome. The orchestrator records its own observations in its own assignment file. Participants append observations as friction occurs, at each iteration checkpoint and before compaction, then finish the file at completion or blockage. Each entry has a stable `<assignment-id>:<sequence>` ID, actor/role, ticket and run, observation, impact, affected instruction or tool, and an optional suggestion. A participant who actually observed no friction may explicitly record `none`; silence, missing files, crashes and unwritable files are not `none`.

Feedback is local, ignored, retained in its original files, and never substitutes for the original handoff or review evidence. Do not put secrets in feedback; sanitize evidence before any durable proposal. Dispatched participants do not create, number, or implement proposals. A reviewer may write only their own feedback file as the exception above; never give a fresh reviewer access to other feedback or feedback links, review history, or proposal triage. Do not include feedback in the reviewed artifact or evidence binding.

At each iteration checkpoint and at completion or blockage, collect available feedback without modifying participant files. On crash or missing/unwritable feedback, preserve whatever exists, record the missing assignment and recovery state in the run record, and recover from the original file if it later becomes available; never invent entries or `none`. Missing feedback alone does not block delivery or invalidate an otherwise valid handoff or approval.

The ticket orchestrator hands the run ID and exact absolute available feedback paths, plus missing assignments, to its factory parent for aggregation and triage. Without a factory parent, it independently performs the same triage under the [tickets constitution](../../../obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md): group equivalent observations, deduplicate stable entry IDs against existing proposals, and create an unconfirmed Draft intake and a distinct, sanitized `PI` Draft ticket using the [process-improvement template](../../../obsidian-vault/tickets-system/templates/process-improvement-template.md) under the project's existing tickets directory. Record source entry IDs in the proposal for idempotent recovery. Use only the project's single authoritative coordinator and shared `nextTicketNumber` for numbered ticket creation; never allocate in a worker or another checkout. If the coordinator is unavailable, retain the originals and report unnumbered drafts/pending proposals without inventing IDs. Proposals are not implementation authorization: confirmed human intake, normal Ready gates, and a separate explicit request for process-improvement work are required before scheduling.

### Review and fix routing

Name the decision the existing gate or scope must make (for example, test validity, execution safety, or implementation acceptance), the applicable criteria, and the observation needed to decide it. Keep all required checks for that decision in scope; naming a decision does not add a gate, replace a required approval, or authorize execution. A blocking finding names the affected criterion, gate or safeguard, what cannot advance, and the observation that would resolve it. Reviewers do not reopen unrelated decisions without identifying a changed dependency or concrete contradiction.

On full, Reviewer A receives requirements, the current scoped artifact and technical evidence, plus relevant original prior findings, fix files and decisions. Start Reviewer B in fresh context with **only** requirements, the current scoped artifact, current technical evidence, and the shared lifecycle policy with the current stage, core outcome and operating boundaries. For scope and ownership review, include the relevant sibling acceptance criteria and ownership as current requirements and relevant existing implementation evidence, all explicitly allowlisted and bound to exact revisions or digests. Supply clean excerpts when a complete ticket or reachable link would expose review history; preserve source bindings. Provide clean, version-bound lifecycle context without links to review history. Do not provide the ledger, prior verdicts, fix narratives, or any attachment or reachable link that exposes them. Inspect links transitively before dispatch: if a current outcome links to review history, provide the bound current artifact and evidence directly, without the outcome wrapper; if those inputs expose history, obtain clean scoped inputs before dispatch. Neither reviewer gets the other's current verdict; each writes a separate file using [review-verdict.md](templates/review-verdict.md).

On Herdr full runs, keep one contextual A session per run, ticket, canonical gate and scope. A new verdict is required on the current binding even when the session is unchanged. Record each attempt and its destination before dispatch, and use the Herdr skill's verified continuation path after the predecessor settles and its original verdict is validated. If continuity is lost or ambiguous, leave the seat open for inspection; an owner-approved restart is not a continuation. On resume, validate an existing original and repair the index instead of issuing the assignment again. B always starts a new session; the clean packet and instructions do not enforce worktree isolation.

Keep one accountable author for a coherent slice and its corrections where the existing role and write scope allow. Route original rejection files, the rejected artifact, and current evidence to that author or the designated non-reviewer fixer; corrections to approved tests always use the Test Correction Gate and its Test Fix Agent. Use [agent-outcome.md](templates/agent-outcome.md) for fixes: require finding IDs or original verdict references, the scoped fix and applicable reruns. For architecture fixes require the corrected architecture handoff. For test fixes require a new test matrix with applicable baseline evidence; for plan-only fixes require the revised bound plan without a RED rerun. Keep retry files separate.

For each affected full gate or scope, obtain both verdicts on the same corrected decision and binding: Reviewer A gets the relevant original findings and fix outcome, and Reviewer B starts fresh with only the clean current inputs. On light, obtain one independent verdict on the corrected binding. A launcher-only fix that changes test execution or evidence requires renewal of the reviews relying on that execution or evidence, not of architecture whose reviewed inputs and decision are unchanged. Do not combine one seat's stale verdict with another seat's current verdict.

## Start and Light Path

After intake and preflight pass, open the factory-pinned delivery locator or pin a new standalone root as described in the [run layout contract](references/run-layout.md). Write the [ticket brief](templates/orchestration-brief.md), capabilities, Git branches, intake revision and authorizations before changing `Ready` (or a resolved `Blocked`) to `In Progress` in both fields. Keep run evidence local and project changes tracked.

On resume, verify the recorded root and original dispatches, outcomes and bindings before reusing any approval. Repair links to a validated original rather than dispatch again; stop for inspection on ambiguous submission or a missing or changed required original.

On **light**, dispatch the implementer with the ticket and acceptance criteria, scoped work paths and targeted checks. Use one [agent outcome](templates/agent-outcome.md) per implementation round for the exact final diff and verification evidence, including affected docs. Apply the [execution boundary check](#execution-boundary-check). For new or changed behavior, observe the expected RED before production changes and GREEN afterward. For existing behavior or other non-behavior changes, record the passing prerequisite or supplemental evidence or other targeted check and why RED does not apply. Link existing design guidance or a short handoff if needed; add no full-path stage files.

Dispatch one independent reviewer per round with the acceptance criteria, final scoped diff and test evidence, linked from the implementation outcome. Require one [review verdict](templates/review-verdict.md). Route original rejection files through the fix loop and suspect tests through the Test Correction Gate. Close only after current approval and targeted verification.

For the private-preview exception, follow [external verification and replay](#external-verification-and-replay), and include evidence that the boundaries held and the journey replayed on the approved target in the same independent review. Do not add full-path milestone files for it.

Record the light implementation checkpoint after GREEN and independent approval; then proceed to closure.

## Full Path

Load `project-architecture-design`. Run architecture, test, code and documentation gates with contextual reviewer A and fresh reviewer B at each gate, even for a short handoff or docs waiver. Apply the file and review contracts above at each stage.

Record the start checkpoint after intake/preflight and each full milestone only after its gate passes. Apply the Git workspace skill's authorization and empty-checkpoint rules throughout.

By default, Milestones 2 and 3 run once for the whole ticket. Use [staged test-first gates](#staged-test-first-gates-full-only) when the original baseline cannot expose meaningful behavioral RED for a required scenario, or when the approved contract permits a safe, independent functional slice before later required operational slices. Do not use staging to omit prerequisites or waive acceptance.

### Milestone 1: Architecture Approved

1. Dispatch the architect with requirements, relevant decisions and current living docs. Require `project-architecture-design`; authorize only the affected docs under `obsidian-vault/docs/<project>/` and the assigned handoff/evidence. Write the proposed handoff as the outcome (common [outcome fields](templates/agent-outcome.md) plus the [architecture references template](../project-architecture-design/references/templates/ticket-architecture-references.template.md)), linking living docs.
   For scope and ownership review, bind and allowlist the relevant sibling acceptance criteria and ownership plus existing implementation evidence for both reviewers. Apply the fresh-review restrictions above; if no relevant siblings exist, record that determination.
2. Review the bound living docs and proposed handoff against requirements. Route an unresolved implementation blocker as written, never as approved; use the Blocked Gate when it prevents safe progress.
3. After both approvals, apply Architecture References, Implementation Handoff and the architecture-ready checklist to the tracked ticket without changing the approved meaning or duplicating living docs. Pass the original handoff and both verdicts to downstream authors through their local dispatches; do not link ignored run files from the tracked ticket. Record the architecture checkpoint.

### Milestone 2: Tests Approved / Baseline Verified

1. Dispatch the test author with the requirements, approved architecture handoff/living-doc bindings and pre-change production revision. Authorize only scoped tests and assigned outcome/evidence files.
2. Require the per-round [test matrix](templates/test-matrix.md) as the outcome: exact test revision/diff, acceptance mappings and observed baseline evidence under the [execution boundary check](#execution-boundary-check). Review expected RED for new or changed behavior and passing prerequisite or supplemental evidence where the baseline already has the behavior. Setup failure cannot advance the gate. If rejected, route the original verdicts to the Test Fix Agent and retain the new matrix and its approvals separately.
3. Record the tests checkpoint under the Git workspace skill's RED rules wherever RED applies, preserving approved RED evidence even if a standalone failing commit is not permitted. Do not edit the matrix to add GREEN.

### Milestone 3: Implementation Approved / GREEN Verified

1. Dispatch the implementer with requirements, the approved architecture handoff and living docs, and the approved test revision, original test matrix and bound baseline evidence, and **both original test verdicts**. Authorize scoped production files, not approved tests. For suspect tests, use the Test Correction Gate.
2. Require an [agent outcome](templates/agent-outcome.md) with the exact scoped implementation diff and GREEN/other results from targeted tests and the relevant suite. Apply the execution boundary check to the delivered inputs. Review the implementation diff, approved tests as technical inputs and current check evidence. Route original code rejections to the Code Fix Agent.
   If this ticket owns replay, follow [external verification and replay](#external-verification-and-replay) on the approved pre-review target and bind the retained replay evidence to the same code review as the offline outcome. If that target is no longer usable, use the Blocked Gate as applicable and obtain approval for a suitable replacement. Do not use a release target before its deployment and review authorization allows it.
3. Record the GREEN implementation checkpoint only after both code approvals.

#### Staged test-first gates (full only)

1. **Approve the whole test plan before production changes.** Use the planning section of the existing [test matrix](templates/test-matrix.md). Map every acceptance criterion and required safeguard to a slice, its real boundary and prerequisite, and the expected baseline result: intended RED for new or changed behavior, a passing prerequisite or supplemental check for behavior already present. Identify cumulative checks, replay, and safeguards required before enablement. Reviewers must verify that each slice can pass under the approved contract without later behavior. Combine inseparable new behavior and safeguards under a broader behavioral RED, or block if no safe proof path can be established. Both test reviewers must approve the exact plan in a `tests` round marked plan-only. That approval supplies no execution evidence and authorizes no implementation. For a rejected plan, a non-reviewer revises it and submits a new binding to both seats in a new plan-only round. Re-review changed plan scope, dependencies, or expected behavior before affected work. Use the Architecture Drift Gate if approved architecture changes.
   Plan which checks must block the first controlled proof, enablement, or closure under [proof and verification sequencing](#sequence-proof-and-verification). Both seats require the plan to show the concrete harm or false conclusion prevented by any check that blocks earlier proof. Approving the whole plan before production edits requires mapping later required checks, not executing them or producing their RED before an independent earlier slice. If that earlier proof depends on a check for safety or validity, verify it first or include it in the same slice. Apply the existing baseline, RED and review rules when each affected slice is reached. Map cumulative-only checks such as whole-ticket replay to the exact final delivery binding rather than inventing a slice baseline. This does not waive the baseline rules for new or changed behavior in a slice.
2. **Require approved baseline evidence for the current slice.** Apply Milestone 2 per slice, with the original production baseline for the first and the exact prior approved GREEN commit or immutable artifact binding for each later slice. Show that the prerequisite succeeds before the targeted assertion runs. Require RED for new or changed behavior. If the predecessor already has the behavior, retain its passing prerequisite or supplemental evidence; if the baseline cannot expose the intended new behavior, correct the staged plan before affected work and obtain approval of the changed plan. A broader test at an existing entry point is valid if it reaches the intended assertion; use the Blocked Gate if no safe proof path can be established. Both reviewers must approve a common binding covering the slice ID, approved plan, exact pre-slice production baseline, scoped tests and observed results. Give both seats a clean version-bound packet of those current inputs, using a source-bound plan excerpt if necessary; do not give the fresh seat prior verdicts, fix narratives or the ledger. Do not authorize untested scaffolding as a substitute.
3. **Approve GREEN before dependent work.** Apply Milestone 3 to the current slice, except that the whole-ticket replay is required only at the final cumulative code review. Intermediate reviews require slice-specific GREEN, affected regression checks, and both code approvals. The implementer may build a real prerequisite for a later slice only as part of the currently approved behavior; it may not implement the behavior the later test is meant to drive. Unfinished capabilities must remain inaccessible on real targets until required safeguards and enablement approvals pass. A rejection, missing verdict, or stale binding cannot advance a dependent slice.
4. **Close on the complete ticket, not a slice.** Reuse `tests` and `code` gate names and unique rounds; record scope in each dispatch and round record. Both cumulative code reviewers must approve the full ticket diff, approved tests and cumulative evidence against the same exact delivery binding, including required observed replay on the approved target. Preserve fresh-context and evidence rules. Reuse the last slice's review only if it meets all these requirements. Then run Milestone 4 and closure normally. Do not mark `Done` while a required criterion, safeguard or replay lacks accepted evidence.

On resume, record any switch to staged gates and approve the plan before new production edits. Keep preserved production changes isolated from the pre-slice baseline, including after escalation from light. Reapply only the current slice's production changes after both reviewers approve its applicable baseline evidence; do not let later behavior enter that baseline. Retain prior originals; reuse approvals only where their exact artifact, evidence, and scope still match. A previously rejected or partial test matrix is not an approved slice. See the [staged worked example](references/worked-example.md#full-staged-private-telegram-wake).

### Milestone 4: Documentation Approved

1. Dispatch the documentation author with requirements and the accepted implementation revision and outcome. Authorize only affected docs and assigned outcome/evidence files.
2. Require an [agent outcome](templates/agent-outcome.md) with a documentation diff or reasoned waiver tied to the exact implementation revision. Review that diff or waiver against requirements and the bound implementation; route original documentation rejections to the Documentation Fix Agent.
3. Record the documentation checkpoint only after both approvals.

### Closure (Both Paths)

1. Use targeted checks for light; on full, run final integration verification (tests, lint, typecheck and build as available).
   For a delivery ticket that owns replay, require accepted [replay evidence](#external-verification-and-replay) on the approved target for the exact delivered revision. Review it through the existing light final or full implementation gate; if final verification changes the reviewed binding, renew affected approvals. A prerequisite can close on its own accepted evidence without claiming the increment was demonstrated.
2. Recheck the final scoped content and evidence against the validated originals linked from the round records. Reopen only affected gates if anything approved changed. Write the [Final Verification Report](templates/final-verification-report.md) (brief for light) with the original paths and digests, exact final bindings, actual commands/results and blockers. Link the exact report from the ticket brief.
3. Move completed tickets `In Progress` -> `Done` only after final checks and current required approvals. Retry failed handoffs while safe recovery is available; use the Blocked Gate for a durable impediment.
4. At run closure, use `development-log-maintenance` to record durable changes or decisions in one concise `DEVELOPMENT-LOG.md` entry, not one per milestone. Skip read-only exploration that produces neither.
5. Record the closure checkpoint through `git-workspace-delivery`. Then hand off the verified branch to that skill for authorized push/PR creation or local-only delivery. Record Git delivery separately from `Done`; lack of publication permission alone does not block verified completion. Neither skill merges.

## Special Gates

### Test Correction Gate

Enter when an approved test or a test already used as RED evidence is suspected wrong. Stop affected implementation; do not bypass the gate by editing the test to make GREEN pass.

Rules:

- Implementer must not change the test.
- Orchestrator records the contradiction.
- Dispatch the Test Fix Agent with the recorded contradiction, bound tests, original baseline evidence and relevant verdicts. It evaluates the issue and changes tests only if valid, writing a new test matrix on full or a shared fix outcome on light.
- Re-verify the corrected test against the exact pre-change inputs before resuming implementation. Require expected RED where RED applies, or the applicable passing prerequisite or supplemental evidence. On full, both test reviewers must re-approve with the new evidence.
- Rerun GREEN after implementation and redo all affected approvals, including the final review on light or both code approvals on full.

### Architecture Drift Gate

Enter when implementation reveals approved architecture is invalid.

Rules:

- Implementer does not improvise design.
- Dispatch the Architect Revision Agent with the original handoff, bound docs and recorded drift. It writes a new architecture outcome through `project-architecture-design`.
- Both architecture reviewers re-approve under the normal review routing.
- Apply the approved handoff and update dependent tickets/docs/tests as needed; renew affected approvals before continuing.

### Blocked Gate

Enter after work has started when a phase cannot safely continue without a decision, dependency, required capability, or review/test evidence that cannot be recovered in the run. A rejection with an actionable fix or an invalid handoff with a viable retry leaves the gate open, not the ticket `Blocked`. Apply [retry routing](#retry-routing-and-bounded-model-escalation) before another attempt; stop only the affected work and its dependents while already authorized independent work can safely continue.

Actions:

1. Set affected ticket status to `Blocked`.
2. Synchronize frontmatter and body status.
3. Add blocker details to Implementation Handoff or Notes.
4. Link the original blocked outcome in its round record and the Final Verification Report; record the unresolved prerequisite, last verified behavior, and what materially different action, decision or observation would unblock the gate. If the worker could not write, record the failed handoff without creating an outcome on their behalf.
5. If this ends the run, log durable changes or decisions at closure as above. Record any durable blocker status through the Git workspace skill; do not publish blocked work as a verified delivery PR.

## Output Artifacts

Keep dispatches, outcomes, immutable artifact/evidence captures, brief, review ledger and final verification report under the pinned, ignored delivery root. Keep feedback at its assigned shared or standalone ignored root. Do not stage local records. Keep only canonical project changes in tracked artifacts. Light uses a `final` round with one independent review lane and no separate full-path milestones.

## Supporting Files

- `templates/orchestration-brief.md`
- `templates/agent-dispatch.md`
- `templates/agent-outcome.md`
- `templates/review-verdict.md`
- `templates/review-ledger.md`
- `templates/round.md`
- `templates/test-matrix.md`
- `templates/final-verification-report.md`
- `references/reviewer-prompts.md`
- `references/fix-agent-prompts.md`
- `references/tickets-system-integration.md`
- `references/worked-example.md`
- `references/run-layout.md`
- `references/decisions.md`
- `references/skill-verification-checklist.md`

## Common Pitfalls

1. Treating `Blocked` as a free-form note instead of canonical status.
2. Updating frontmatter status but forgetting the body status line.
3. Duplicating architecture docs inside tickets instead of linking `obsidian-vault/docs/<project>/`.
4. Letting Reviewer B see prior review history and lose fresh perspective.
5. Implementing new or changed behavior before observing valid RED, or before both test approvals on full; forcing RED for behavior already present.
6. Letting implementers weaken tests or carrying approval forward after evidence changes.
7. Treating milestone approval as authorization to commit.
8. Logging exploratory work or treating the development log as a milestone diary.

## Verification Checklist

- [ ] Tickets were parsed from the real tickets-system format.
- [ ] Status values stayed within the canonical set.
- [ ] Frontmatter/body status remained synchronized.
- [ ] Source intake confirmation, path selection, and capability preflight were verified.
- [ ] Architecture, when applicable, used `project-architecture-design`; tickets link to living docs rather than duplicating them.
- [ ] Light has independent final diff and test-evidence approval; full has contextual and fresh approvals of all four gates.
- [ ] New or changed behavior has valid RED before production code and GREEN afterward; existing behavior is recorded as such. Setup is recorded separately and applicable approvals were renewed after corrections.
- [ ] Every required handoff came from its assigned author and path, had only authorized changes, and bound exact artifacts and check evidence; closure links the original accepted files.
- [ ] Checkpoints and publication matched their separate Git authorizations; ticket completion and PR status are distinct; nothing was merged.
- [ ] Tickets ended as `Done` or `Blocked` with evidence.
- [ ] Durable changes or decisions, if any, were recorded once at run closure.
