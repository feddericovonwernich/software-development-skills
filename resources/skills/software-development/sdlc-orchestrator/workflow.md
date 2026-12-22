# Shared SDLC Workflow

This is the canonical workflow for `sdlc-orchestrator` and `sdlc-herdr-orchestrator`. Both follow this document and its linked templates and references without overriding its gates or handoff contract. For a read-only, negative-only readiness triage, use the [entry-point fast path](SKILL.md); a positive judgment, delivery, resume or mutation requires this entire workflow and its required context.

## Factory CLI

From the project root, `factory` below means `.software-factory/bin/factory`, or `<factory-source>/src/bin/factory` when using the source checkout; do not assume it is on `PATH`. Put `--root ROOT` before the domain. Commands return JSON `ok`, `violations`, `judgment_required`, and `data`; exit 0 means structurally successful, 1 a violation or operational failure, and 2 invalid usage. Resolve every violation and each applicable judgment before advancing. CLI checks never prove authorization, authorship, semantic sufficiency, fresh-context isolation, real-world effects, or approval.

For new records use the CLI-produced YAML frontmatter and the linked templates for substantive content. In particular outcomes carry the dispatched identity, `status`, evidence as relative `{path, sha256}` entries, and review verdicts carry `verdict`; `APPROVED` also carries `approved_decision` and `approved_binding` matching the assigned decision and binding. The binding manifest and exact revision follow [rounds](../../../docs/ticket/rounds.md#pin-bind-and-dispatch) and [gates](../../../docs/ticket/gates.md), the closure manifest [factory closure](../../../docs/factory-closure.md). Do not rewrite historical runs to this schema.

For managed launches, work only in the assigned execution and generation. Stop on stale authority. Inspect one writer with `factory --root WORKTREE execution inspect DISPATCH`. Within an active ticket use `objective inspect RECORD` and [review recovery](../../../docs/ticket/reviews.md#recover-a-contextual-review), not a ticket replacement. `execution reconcile RECORD` checks transfer after a BLOCKED ticket handoff. Publication, acceptance and idle are not release. Follow [writer reconciliation](../../../docs/recovery/writers.md#reconcile-writer-authority): hold affected work for active or uncertain writers, refer `request_legacy` to the scheduling owner, and on `proceed` still check handoffs, effects and authorization. Independently establish stop and retire an interrupted execution before settling its abandoned claim. The coordinator that dispatched a writer holds [retirement authority](../../../docs/recovery/writers.md#retirement-authority) over it.

High-value commands (use actual pinned paths, verified digests and explicitly authorized decisions):

```sh
factory --root ROOT ticket validate SLUG ID                 # add --resume or --allow-pi only when applicable
factory --root ROOT run resume-check RECORD
factory --root ROOT run route RECORD --mode full --predecessor present --reason TEXT # existing boundary
factory --root ROOT binding inspect RECORD BINDING_MANIFEST
factory --root ROOT handoff validate ROUND ASSIGNMENT ATTEMPT > "$SCRATCH/validation.json"
# Stop and independently review the saved result and original before accepting.
factory --root ROOT handoff accept ROUND ASSIGNMENT ATTEMPT --validation "$SCRATCH/validation.json" --writer OBSERVED_WRITER
factory --root ROOT review check ROUND --binding SHA
factory --root ROOT gate check ROUND --binding SHA
factory --root ROOT closure check CLOSURE_MANIFEST
```

The receiving orchestrator saves the complete successful JSON in the assignment's `scratch_dir` from `dispatch prepare` (`SCRATCH`; create the directory if needed). Read it, including `judgment_required`, and inspect the original, actual writes, evidence and technical meaning. Supply the independently observed writer, not a value copied from JSON. Accept only after that review; on mismatch, stop and investigate before validating and reviewing again. `--digest SHA` remains an alternative to `--validation FILE`. Acceptance records receipt, not approval.

Inspect the `binding` result, compute the actual current binding from retained requirements, artifact and evidence, and pass that external digest to the gate. A valid gate or closure check does not replace the policy decisions below.

## Overview

Use this skill to implement tickets after requirements intake is confirmed and tickets are `Ready` under `obsidian-vault/tickets-system/<project>/tickets/`.

This skill owns ticket delivery status, architecture handoff, verification, review, and closure. It must follow:

- `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/OBSIDIAN-USAGE.md`
- `skills/software-development/project-architecture-design/SKILL.md`
- `skills/software-development/development-log-maintenance/SKILL.md`

Core principle:

> The active brief owner accepts handoffs. No ticket orchestrator, including a replacement, may write an assigned handoff or take a review seat. No author approves their own work. Reviewers do not modify the work under review. A non-reviewer applies fixes; approval covers only the reviewed artifact and evidence.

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

Read and write only frontmatter `status`; ignore legacy body mirrors. Do not invent statuses such as `Architecture Ready`, `Needs Review`, or `QA`. Use checklists, round records, or report states.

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

Run `ticket validate` for each actual ticket and its linked intake; use `--resume` only for started work and `--allow-pi` only for a separately requested process-improvement delivery. Resolve structural violations and independently verify explicit user confirmation of the delivered scope, meaningful actor/behavior/outcome, constraints, happy and edge/failure scenarios, traceability, and complete readiness. A `Ready` label or no open questions is not confirmation.

Compare scope and ownership with sibling tickets and current implementation: one coherent delivery outcome, owned behaviors, exclusions, concrete dependency evidence and verification. An integration checklist is not an implementation assignment. For unstarted delivery verify the confirmed Demo contract, exactly one replay owner, this ticket's replay or named prerequisite evidence, and an authorized verification target usable before review. Include the contract reference and boundaries in worker and review inputs. Preserve started scope on resume; never claim demonstration without replay evidence. Exclude process-improvement tickets (PI type, or `queue: PI` or `process-improvement`; `ticket validate` refuses a type and queue that disagree) from normal scheduling without the separate explicit request and ordinary gates.

If readiness fails, leave unstarted `Draft`/`Ready` unchanged unless the user explicitly wants it tracked as blocked. After start use the Blocked Gate when the gap is durable.

## Risk and Capability Preflight

`run init` pins the tracked `Role` (Delivery or Integration checklist) and linked intake's replay owner. Use `--checklist` exactly for Integration checklist. A sole matching ticket ID forces replay. Count wiki targets, not aliases; ignore intake and epic IDs. Resolve prose or competing tickets yourself and add `--replay-required` when applicable. Stop on planning drift.

Before production, assess the executable boundary on the predecessor. Use `run route RECORD --mode light|full --predecessor present|absent --reason TEXT` for Delivery. Choose `present` if the intended or a legitimate broader existing entrypoint can reach the assertion, even if the behavior is new. Choose `absent` only for a genuinely new boundary with no such entrypoint. Explain the observation in the reason. Unknown or failed setup is not absence: resolve it before routing. Use `inputs/ticket` for preflight evidence. For Integration checklist use `--checklist` instead of `--predecessor`.

`absent` selects **full staged** regardless of requested mode. Staff and dispatch for the returned route. This does not grant a Not Applicable baseline; apply the [staged proof and review rules](#staged-test-first-gates-full-only). Add `--staged`, `--docs-required`, `--replay-required` as applicable. On resume inspect `run resume-check RECORD`; retain prior decisions, reassess legacy work before continuing and record newly discovered absence before affected work. Never rewrite history. The route can only strengthen: no downgrade, checklist substitution, or omission of an opened documentation decision. A staged switch supersedes whole-ticket tests/code with the reviewed plan, slices and cumulative review, never with fewer approvals.

At initial routing, choose **light** only for a single confirmed, `Ready` ticket with an independently verifiable, local, reversible change that does not alter shared interfaces, permissions, sensitive data, or persistence/migrations. Epic linkage does not affect routing. Deployment changes require **full**, with one narrow exception: the ticket owns replay and its deployment change only packages or configures the confirmed disposable private preview, with trusted participants, synthetic data, no public exposure, no production credentials or state, and no shared deployment changes. Establish every light condition before using the exception; a POC label or deadline is not evidence. Use **full** otherwise. On resume, recover the recorded path and recheck scope and risk; `In Progress` or a resolved `Blocked` status alone does not disqualify light. Use full if prior light eligibility cannot be established.

Before changing ticket state, establish authorized write access to the affected checkout and project artifacts, the ability to run required checks, and staffing for the selected path. Authors, fixers, and reviewers can be assigned to capable people or agents; do not assume delegation tools. Full needs an implementer distinct from the orchestrator and two distinct reviewers (contextual and fresh) at each gate, neither an author of the reviewed artifact. Record each reviewer's identity, role, verdict, and evidence. Self-review, an unstaffed role, or a missing verdict never counts as approval.

Confirm workers can read the exact dispatched revisions and write their assigned outcome and work paths, that the run directory is ignored, and that the orchestrator can inspect actual changes (including ignored run files), attribute writes and retain immutable evidence. On full, confirm Reviewer B can start with fresh context. Use runtime file/tool restrictions where available; otherwise the dispatch is an instruction, not a sandbox. If isolation or attribution cannot be established well enough to validate the gate, treat it as a missing capability.

If light work reveals higher risk, stop, record the switch to full and repeat preflight. Preserve the in-flight diff. If production changes already exist, use an isolated pre-change revision for architecture and the applicable baseline decision. Obtain both reviewers' approval at the architecture and test gates before reapplying or revising the preserved implementation, verifying GREEN, and proceeding to implementation review and any required separate documentation decision. If the baseline or staffing is unavailable after start, use the Blocked Gate.

Before changing ticket state, use [git-workspace-delivery](../git-workspace-delivery/SKILL.md) to verify versioned intake and any required merged planning PR, prepare the dedicated work branch, and record separate authorization for commits, push, and PR creation. Its checkpoint and publishing rules apply to both paths.

If a required capability is missing before start, report the gap and leave the ticket unchanged. If lost after start, use the Blocked Gate and record what evidence is missing. If write access itself is lost, report that `Blocked` could not be persisted and who must record it. Resume a blocked ticket only after the blocker is resolved and preflight passes again.

Use [architecture evidence timing](../project-architecture-design/SKILL.md#readiness-and-poc-evidence). Do not treat implementation-dependent proof as missing preflight evidence when the contract and safe fallback are clear; require acceptance evidence before Done for its owner. Do not use real credentials, data or other sensitive capabilities before safeguards pass. Accepted hardening tickets do not block the POC; never waive review gates or change scope to pass.

### Sequence proof and verification

For each requirement and check record its earliest blocking milestone, why, and the smallest proving observation in the brief or staged plan. First show the smallest real user-visible behavior through its actual boundary, including safeguards or negative cases needed for a safe, meaningful controlled proof. Sequence more complex security, reliability, recovery, consistency, migration and operational checks afterward only when the proof does not depend on them; without a safe isolated route verify the safeguard first. A request for an earlier gate must name the concrete harm or false conclusion prevented.

Label assignments and reviews **functional proof**, **operational verification**, or **harness preflight**; label constituent checks in combined reviews without new seats or split decisions. Report functional proof separately from enablement and closure blockers. These labels do not authorize execution or enablement: keep capabilities disabled outside authorized controlled proof until safeguards and approvals pass. Preserve exact-revision evidence, independent reviews and replay before Done.

For genuinely out-of-scope work apply the [lifecycle policy](../socratic-requirements-intake/references/application-lifecycle-policy.md#decide-before-expanding-design). The single authoritative ticket coordinator checks equivalent scope and reuses or allocates a follow-up in the same serialized operation under the constitution and ticket template. Record source ticket, deferred scope, limitation, risk, sanitized evidence, owner and target stage or revisit trigger. Use Tech Debt for hardening, otherwise the appropriate type. If authority or state is uncertain retain an unnumbered draft. Never defer an explicit acceptance requirement or a safeguard needed in the current operating scope.

### Execution boundary check

Before review exercise the cheapest permitted real boundary. For a new or changed boundary use the actual launcher with intended runtime identity, permissions, mounts and dependencies; a harmless payload is acceptable. Retain what loaded, including built entry point, production/test revisions or digests, dependencies, fixtures and output outside teardown, bound to the artifact. Reuse preflight only with matching inputs and conditions; an unchanged harness needs no separate assignment when targeted checks establish its boundary.

Record setup separately as **passed**, **setup failed** or **not run**, and behavior as **behavioral RED**, **behavior passed**, **not run**, or the actual unexpected failure. Wrong runtime, missing prerequisite migration or loaded-input mismatch is setup failed and behavior not run even on exit zero; repair and rerun before review. If migration is under test judge the assertion reached through the real migration boundary. Plan review is not execution evidence. Behavioral RED means the exact pre-change baseline reached the assertion and failed for the expected reason; a negative check that never started the feature proves nothing. Existing behavior gets passing prerequisite or supplemental evidence, not fabricated RED; this cannot replace RED for new behavior or final verification. Preflight is neither approval nor external-effect authorization.

If the baseline cannot expose new behavior use a broader real boundary or the [full staged baseline rules](#staged-test-first-gates-full-only), never force RED. For a staged Not Applicable predecessor, test review checks successful predecessor setup and observed absence rather than a nonexistent launcher; exercise the actual built candidate before code review. Do not defer setup or safeguards needed to establish eligibility or run safely.

### External verification and replay

Verify authorized offline work separately; offline acceptance, preflight and review neither authorize a real effect nor replace replay. The replay owner or an explicitly authorized verifier operates only within the approved target, exposure and effect scope, including setup and cleanup. Before any real effect, establish readiness without causing it; bind the action, target, exact revision or immutable artifact, correlation identity, independent evidence and retention outside teardown. Record how to distinguish **not started**, **success**, **failure** and **unknown**. Do not submit without authority, safe readiness and observable correlation.

In a factory run publish the pinned attempt and conflict scope through the factory handoff and await acknowledgment of the hold for that exact attempt; acknowledgment is not authorization. The hold survives turns, exits and replacement. Finish and validate the original offline outcome before implementation replay on its exact artifact. For delegation bind artifact, authorized scope, attempt and factory acknowledgment in the verifier dispatch and outcome; otherwise retain the bound evidence directly. Bind offline and replay evidence to the same existing review without rewriting originals.

Capture independent target evidence before teardown and bind it by path and digest to the correlation identity, target and exact revision. A timeout, missing/conflicting observation or launcher receipt does not prove execution or success; classify uncertain effects **unknown**, including possible partial effects after failure. Immediately hold retries and conflicting work, including same-turn setup/cleanup; recover the hold on resume and reconcile scope before proceeding. If reconciliation is impossible, only a recorded authorized safe disposition explicitly covering the action and uncertainty permits proceeding; it is not success or a proof waiver. Continue independently authorized, nonconflicting work. Replay-dependent acceptance and Done remain open until the exact delivery evidence passes its gate.

## Integration checklist path

Use verification-only instead of implementation milestones, with the same intake, versioned planning, Git authorization, binding, status and independent review rules. Staff the orchestrator and light or full reviewers; do not assign an implementer for delivery-owned behavior. Before starting map every acceptance behavior to its owner and current evidence or an explicitly accepted deferral, checking actual dependency evidence and integrated revision rather than Done labels. If missing, leave an unstarted checklist unchanged and continue independent work.

After preflight record the run and transition to In Progress. Collect bound requirements, delivery outcomes and the integrated revision; execute required end-to-end verification and record actual commands, results and criterion-to-evidence map in the final report. Partial or controlled proof is not required real integration proof; label accepted deferrals, never verified. If this checklist owns replay, follow [external verification and replay](#external-verification-and-replay) and include evidence in the reviewers' packet and final report.

Independent reviewers, not the evidence author, approve the exact map, evidence and revision: one on light, contextual and fresh on full. On rejection or stale binding retain originals, correct or rerun and renew affected reviews; missing proof after start uses the Blocked Gate. Only current approval and successful checks permit Done. This path authorizes no implementation, fabricated RED or safety waiver.

## File Handoff Contract

Apply the [factory artifact provenance contract](references/artifact-provenance.md) when creating planning or delivery records or retaining raw evidence. Bind provenance before the first handoff; never rewrite a retained original when resuming or copying it.

The dispatch and the assigned author's original outcome are the only inter-agent work handoff. The orchestrator owns dispatches, the brief, round records, closure and ticket status; on full it does not implement production code. Workers may write only their own outcome, their own assigned feedback file when reporting friction, and explicitly authorized work/evidence paths. Reviewers may write only their own verdict and optional assigned feedback, never the artifact, evidence, ticket, round record or another participant's output. Feedback is separate from review inputs and is not an approval or work handoff. Only non-reviewers fix rejected work; no one approves their own work.
If implementation reveals substantial work owned by another ticket or outside the approved scope, preserve existing work and stop only the affected work. Check existing ownership; propose a transfer, dependency or split and continue independent in-scope work. Apply the lifecycle policy to deferrable concerns. Ask the user-facing coordinator when an agreed outcome or boundary would change; retain all existing approval, review, versioning and safety gates.

Use the [run layout contract](references/run-layout.md) to pin or open the delivery root and resolve round and attempt paths. Verify required retained originals by recorded root, path and expected SHA-256; stop the affected gate on missing or changed evidence. Factory scheduling and feedback are not delivery evidence.


### Bind the reviewed content

Bind a full commit SHA only when it contains the exact scoped content; otherwise retain the exact base-relative diff and immutable snapshots, including relevant untracked inputs, deletions and uncommitted check output. A branch, live path or unbound claim is not evidence. Use `factory --root ROOT evidence capture RECORD SOURCE ROUND_RELATIVE_EVIDENCE_PATH` to retain each snapshot, and `evidence capture RECORD OUTPUT_FILE ROUND/evidence` to retain a check you ran from its output file, and `binding inspect RECORD MANIFEST` to compute the ordered requirements/artifact/evidence binding described in [rounds](../../../docs/ticket/rounds.md#pin-bind-and-dispatch).

Select existing retained inputs in a [draft](../../../docs/ticket/rounds.md#pin-bind-and-dispatch). Use `--inputs DRAFT` before authoring. After accepting the producer and capturing the scoped artifacts and evidence, create a **distinct post-author review round** with `--review-inputs DRAFT` (also `--checklist` for verification-only). For `snapshot`, map each checkout path to its retained artifact path or null for deletion. The factory checks checkout bytes and derives Git modes, hashes, accepted producers in brief order and the review manifest. Never reuse a pre-change binding as implementation evidence.

Each verdict names its decision and exact inputs. After a material change record what changed, affected decisions, retained or renewed approvals and original round/verdict links. Supersede only affected rounds. Retain approval only for the same decision, scope and exact reviewed inputs; an unchanged checkpoint does not invalidate it.

Keep historical observations for context only. Bind setup, behavior and any separate authorized replay to the exact candidate. Record each check's revision and retained evidence even in blocked reports. Earlier verifier acceptance cannot override a conflicting revision. Reuse checks only on unchanged candidates. Record correction **before** collecting fresh baseline, GREEN and required replay; copying identical bytes does not renew them.

Increase round numbers per gate and scope; never backfill. Preserve `accepted_producers` and `prerequisites`. Accept every contributing original before review creation. A later acceptance cannot repair an earlier review; renew it. Never invent producers for orchestrator-owned checklist or cumulative evidence.

Create dependent reviews only **after** predecessor gates pass. Resolve upstream retry holds and corrections before dependent work. Staff only the newest round for a gate and scope. Reconcile late originals in place; changed verdicts require fresh dependent production where applicable and a new review, not a retry. Include preserved light `final/ticket` contributors in every full code binding and whole-ticket code contributors in staged code bindings, in brief order. They cannot review the carried implementation. Never put these historical links in fresh packets.

### Dispatch, receive, validate

Follow [telemetry](references/telemetry.md) on traced Herdr runs; telemetry is not gate evidence. Create the round with `factory --root ROOT round create RECORD GATE NUMBER --decision TEXT --scope SCOPE --mode MODE` and the input option above, then use `factory --root ROOT dispatch prepare ROUND ROLE --prerequisite PREREQUISITE --assignment ID --attempt N --writer WRITER --body DISPATCH_BODY`. Give each review lane, one reviewer role of one gate decision, its own prerequisite and keep it for that lane's later attempts in the decision, so that one reviewer's stalls never halt another and a lane cannot leave its own halt (ADR-035). Preserve separate seats and writable paths; include acceptance criteria, authorized scope, exact versioned inputs, checks and stop conditions. Record tracked, untracked and assigned ignored-path baselines before dispatch; compare actual changes and attribution on receipt. Serialize or isolate ambiguous writes; preserve unrelated work.

Start with `factory_assignment_context`. Give the assigned tool the Markdown body and evidence files or retained references. Authors, fixers and verifiers use `factory_submit_outcome` or `factory_report_blocker` ([CLI equivalents](templates/agent-outcome.md)); reviewers independently choose a [verdict](templates/review-verdict.md) and use `factory_submit_verdict`, including for blockers. Do not copy identity, hashes, or destinations. Use `factory_capture_evidence` for early capture, and `factory_run_check` when the dispatch binds a check. Write drafts only in authorized scratch space, never in managed records or the installed runtime.

`handoff validate` requires the original and its matching publication receipt. If interrupted after the receipt, the same writer may retry identical publication against the original dispatch. Never add a receipt to an unsupported original. Once the assigned writer demonstrably cannot act, the coordinator that dispatched it ([retirement authority](../../../docs/recovery/writers.md#retirement-authority)) may run `dispatch settle DISPATCH --authorized --writer-inactive --digest SHA --reason TEXT` with the independently checked rejected outcome digest (receipt digest if only the receipt exists). Retain all originals and use a new attempt. See [unsupported publication](../../../docs/recovery/writers.md#unsupported-publication).

Reply with the original path and status. Validate and accept only after independent attribution, allowed-write, completeness and evidence checks. `COMPLETE` / `REQUEST_CHANGES` is a valid rejection, not approval; `BLOCKED` is not approval. Approval must match the exact decision and binding. A digest alone proves none of authorship, correctness or completeness.

On resume use `run resume-check` and inspect the recorded destination first; repair a link to a validated original, never rewrite it or recover it from chat. An invalid or missing handoff keeps the gate open. Reconcile ambiguous submission and writer state before retry; a confirmed retry uses a new attempt and path, and a corrected binding a new round. Route a valid `BLOCKED` as written and use the Blocked Gate for durable impediments. Use `review check` for the decision alone. Before advancing run `gate check` against the independently computed current binding and resolve its violations and remaining judgments.

Review creation, reviewer preparation and reservation, `review check` and `gate check` give one answer on whether a binding may be reviewed. A `review_preflight` refusal means no review may be spent on that binding yet. Act on each finding's `remedy` as [gates](../../../docs/ticket/gates.md#bind-and-advance) describes, and do not ask reviewers to judge the missing proof. Proof cites execution output, never a note or typed summary: bind the worker's captured output file or the observed check's output, not your own summary of it (`evidence_authored`).

### Keep the objective active

`COMPLETE` describes the assigned milestone or checkpoint, not the whole ticket. Pending downstream work is not a dependency blocking this unit. `dispatch prepare` selects the unit and leads the dispatch with it under `## Assigned unit`: its scope, verification, `integration` and the later units that follow in their own assignments. It also returns that unit as `assignment`. Everything after it, the parent acceptance under `## Context only (not this assignment)` and your body under `## Coordinator notes`, is context: it never widens the unit's scope or credit. Write notes for the unit `assignment` names. If it is not the work you expected, run `objective inspect`; never redirect the worker through the notes. Only an `integrate` checkpoint is integration. Storage, component and recheck proof never counts as integrated behavior. `dispatch prepare` also returns `completion`: what completing this dispatch requires (`kind`, `change`, `proof`, `reason`). Only a dispatch whose `completion.kind` is `recheck` or `verify` may complete without a product change: a recheck with fresh execution output retained for that assignment, a verification only through an observed pass of its bound check. When a dispatch permits a recheck, verify surviving work against the current approved inputs with fresh execution evidence. Never change working code merely to produce a diff.

The absence of the assigned deliverable is the starting condition, **not** a missing input. Implement the assigned behavior and run its check. A helper or isolated assertion is not a stopping point while the assigned behavior remains actionable. On `continuation_required` continue the **same assignment**. Use `PARTIAL` only with an evidenced change and a specific dependency repair, real resource limit or authorized pause. For an unsuccessful implementation attempt retain the failed execution diagnostic with `NO_PROGRESS`. Stop for safety or a concrete impediment; never invent a change, attempt, result or permission. [Outcome format and examples](../../../docs/ticket/objectives.md#execution-objectives).

Use one stable prerequisite per implementation scope, separate from test and reviewer seats. Supply repeatable `dispatch prepare --write-scope PATH` for bounded work, including explicitly assigned ignored paths. Keep scratch, logs and temporary inputs in the assigned scratch directory. When work spans distinct components with a shared executable boundary, decompose **within** the scope: pass `--steps FILE` once. The ordered JSON list contains `{id,writes,check}` objects; `writes` is an array of allowed relative product paths, `check` a falsifiable result. Finish with `integrate` for the actual wiring and original end-to-end check. To make an approved test count only when the factory observes it run, also pass `--check FILE` on an implementation dispatch: JSON `{setup, test, report, timeout_seconds}` with argv lists, a test command that names an approved test path and a `junit` report path (the only supported format). Any implementation dispatch that binds a check completes only on the run the worker starts with `factory_run_check`; [factory records](../../../docs/ticket/rounds.md#observed-checks) describes the refusals and their actions. Prepare one assignment at a time, omitting `--steps` on continuations. Accept each original before advancing. Checkpoints are not gates. Bind the integrated author's fresh evidence to the reviewed behavior and closure; preserve all required independent seats.

After each original, validate attribution and evidence and accept the accurate record, including an honest stop. Use `factory --root WORKTREE objective inspect RECORD [PREREQUISITE]` before replacement, handoff or stopping. `closed: true` means verification closed the ticket: there is nothing left to do unless a new round reopens it. `COMPLETE` still requires semantic review. `PARTIAL` means inspect and continue verified work. For `NO_PROGRESS`, record `stalled` for that exact identity. For `IMPEDIMENT`, repair what is authorized, rerun the failed operation and record `resolved --reason TEXT --expected TEXT` only on evidence. Do not modify protected tests; use the test correction gate. Route missing authority to its owner, reconcile unknown effects, never infer consent. `INTERRUPTED` requires reconciliation, not a fabricated worker report.

**Act on a safe next action before yielding.** Repair a prerequisite, narrow the boundary, replace an ineffective worker or execute an authorized escalation. Do not just recommend a retry to the user. A real wait retains its owner and wake condition. Stop equivalent work at the limit; reserve a materially different approach with `retry record … --disposition strategy --reason TEXT --expected TEXT` for the next exact assignment. An incidental repair does not reset the objective's budget or lower its retained model. On evidenced exhaustion give the factory the originals, attempts, last verified result and specific decision needed; use `assignment block-ticket … --decision TEXT`. Never turn an idle pane, unfinished step or unsubstantiated stop into a blocked ticket.

Use the **objective's actions**, not the historical retry budget, to decide what is possible. `settle` means record the accepted attempt's actual result and model first. For a useful, evidenced scoped `PARTIAL`, settle `resolved`, inspect again, and continue the same checkpoint or repair an earlier dependency. Whether a verified partial earns another continuation is the objective's answer, not yours. Repeated partial churn is a stall, not new capacity. Do not reserve another strategy for verified progress. `reconcile` is not permission to retry.

For an oversized outstanding checkpoint, use `dispatch prepare --milestones FILE` when `canDecompose` permits it. Provide 2–6 ordered `{id,writes,check}` children within the parent’s scope once; no nesting or replanning. Assign the **current child only**, keep the parent step, prerequisite and approved tests, and omit `--milestones` thereafter. Inspect `nextMilestone` after acceptance. Verify real new behavior, not formatting or a recycled log. A verified child earns advancement, not new retries. After the last child assign the original parent check with fresh proof before advancing; repeat dependent checks after repairs. Never let a child close the parent or skip integration or independent review.

When a correction affects a completed component, assign a fixer `--restart-step ID` on the same approved inputs. Repeat that step and every dependent step through fresh integration. Retain new check evidence at each step, including unchanged downstream code. Never reuse an earlier result as proof. A changed unaccepted original (`progress_mismatch`) requires reconciliation; after confirming inactivity and authority, use `dispatch settle` with `--writer-inactive --digest SHA` and retain both the receipt and rejected bytes.

After an independent `REQUEST_CHANGES` on integration, inspect the objective again. If it offers `restartSteps`, choose the earliest affected checkpoint and reopen it with a fixer. This is a bounded correction of reviewed work, not an equivalent retry or a reason to change approved tests. Retain the same prerequisite and repeat independent review on the corrected candidate.

### Retry routing and bounded model escalation

Preparation, inspection and reservation require the active route and newest round for every role. Use `independent` on light, `contextual-a` and `fresh-b` on full. Inspect retries before launch or continuation. An unresolved author or fixer claim excludes equivalent writers across rounds. Reconcile valid originals. For a claimed attempt with a missing or invalid original, confirm the writer cannot act before using `dispatch settle DISPATCH --authorized --reason TEXT`. For an obsolete dispatch, add `--never-launched` only after verifying no submission, claim or outcome. Record observations; never infer inactivity from missing files. Retain the dispatch, settlement, any claim and rejected bytes. Use a new attempt and open a new production round after renewed tests. Retirement supplies no approval and clears no retry or effect hold. Changed historical bindings or accepted evidence stop advancement, including superseded attempts.

Reconcile ambiguous submission or effects before retrying. Use `factory --root ROOT retry inspect RECORD PREREQUISITE` and `factory --root ROOT retry record RECORD PREREQUISITE --assignment ID --attempt N --disposition stalled` to retain attributable attempts. Keep the same stable prerequisite across equivalent dispatches. When `retry inspect` reports `haltEquivalent`, stop equivalent dispatches even across assignments, workers or production rounds; `retry record` refuses another equivalent stall. A review lane whose round's latest attempt resolved with an accepted verdict is the exception for its next review: `resolvedProgress` admits it as verified progress (ADR-041). Keep the strategy that worked, and reserve nothing. Link attempts and record last verified behavior, the prerequisite and a materially different next action with a falsifiable result. Continue independent work. Only the scheduling owner can request a [human-approved new retry round](../../../docs/recovery/budget.md#renew-an-exhausted-objective). A model turn, repair, worker change or ticket handover never resets the budget. A budget governs only the dispatches registered under its prerequisite: `retry inspect` names its `lanes` and the decisions it `governs`, and `retry record` refuses an attempt dispatched under another prerequisite (`retry_unregistered`). A rejected review is not a stall: `retry record` refuses `stalled` for an accepted verdict (`review_not_stall`); record the verdict's disposition instead.

When `resetAction` is `request_reset`, on an objective or on a review's `next` for a review lane, retain the exact exhaustion evidence and get a decision-bound blocked handoff to the factory; one already accepted for an unknown effect, once the effect is reconciled, also serves. An objective whose `waitsFor` names that review's decision does not hold the handoff. When `resume_authorized`, verify the new ticket assignment and pursue the approved plan on the existing checkpoint. Retain the dispatch model. `retry inspect` offers the round's capability slot as `upgrade`, or as `retain` in a later round that kept a model; it does not know which seat stalls. The stalled lane's seat decides the disposition, as below: `--disposition retained`, both models equal to the model that seat runs under this budget, when that model is already its harness's upgrade target, otherwise `upgraded`. `retry record` refuses the other. A retention reserves a fresh session for a different diagnosis and consumes the round's capability slot without claiming an upgrade.

Diagnose before changing models. Repair deterministic setup failures directly; route missing authority, unavailable capabilities and unknown external effects to their existing authorization, capability or reconciliation path. A stronger model is an option only after valid inputs and a runnable boundary are established and the repeated failure is reasoning, diagnosis or orchestration. The ticket orchestrator may authorize a worker upgrade within approved model and cost policy; only the global factory orchestrator may upgrade a ticket orchestrator, on a replacement attempt and to the upgrade target of the ticket seat's harness. Model choice grants no new permissions. If an eligible model or verifiable selection mechanism is unavailable, record the limitation and choose another safe strategy without silent fallback.

Reserve a capability step only when `retry inspect` offers `upgrade` or `retain`. The ledger keeps the count across resume, replacement and model changes, and `retry record` refuses a second one. Bind the upgrade to the prerequisite and exact assignment and attempt in the existing record before submitting it. Record the authorizer and policy or decision, prior and intended model, reason and one falsifiable expected result. Dispatch the objective, exact bound inputs and only prior observations allowed for that seat. Reserve with `--disposition upgraded --authorizer ID --policy TEXT --seat SEAT --prior-model MODEL --model MODEL --reason TEXT --expected TEXT` before preparing the dispatch. `--seat` is the seat `dispatch inspect` reported for the stalled lane; its harness's configured upgrade target is the only `--model`, and `--prior-model` is the model that seat's lanes run under this budget: the model it retained, or its own (`runtime lane`); another is refused. A lane already on that target reserves it with `--disposition retained` and `--model` equal to `--prior-model`. Only seats that dispatches run on can be reserved, never an orchestrator's. Prepare the reservation for a lane of that seat; the retained model never reaches another seat's lanes, and a seat moved to another harness is refused before preparation or launch. A capability reservation starts a fresh session: `--seat` must be the seat of a lane this prerequisite governs (`retry inspect` lists `reservableSeats`). A live contextual Reviewer A continues without a retry model, and its seat is refused while the original continues (`upgrade_not_allowed`); once its budget has spent the strategy, `objective inspect` asks the owner. A preparation binds its route: resume an interrupted one only as it was prepared, as a continuation or a fresh session. `dispatch prepare` refuses a role whose seat the pending reservation does not reach (`retry_held`), naming the reserved seat. Record `unknown` or settle `resolved`/`stalled` under the same assignment and attempt; include `--actual-model MODEL` on upgrade settlement; an ambiguous submission holds the upgrade slot until reconciled. Preserve prior originals, author/model attribution and review bindings. If the upgraded attempt yields no new evidence or viable approach, stop model escalation and revisit the boundary, scope or dependency.

Use the runtime's supported selection mechanism. After the current turn settles, prefer switching the existing session if context reuse is allowed and the exact model can be verified before assigning the next turn. Otherwise use a fresh seat with the prior actor unable to act, and verify the exact model before that seat can execute the assignment. Never run duplicate live seats or pass protected history to a fresh reviewer. Preserve role, authorization, handoff and continuity rules; a model change applies only to subsequent work.

### Pre-review handoff check

Before any review, validate the exact dispatch, original upstream handoff, recorded binding and verdict destination as above. For orchestrator-produced evidence, verify provenance and exact binding without inventing a worker outcome. Use `evidence verify` for retained bytes, `evidence revision` for versioned source, and the [execution boundary check](#execution-boundary-check) when applicable. Independently assess evidence completeness and inspect all transitive links and attachments under [review and fix routing](#review-and-fix-routing). A missing, stale, misattributed, incomplete or disallowed input holds the review; route repair to its author or prepare a clean bound packet, never ask a reviewer to repair the handoff.

### Process feedback

Report concrete process friction only. Authorize one output-only file `<feedback-root>/<assignment-id>.md` per assignment, with a ticket-scoped unique ID including the attempt. The factory supplies an absolute shared ignored root; standalone uses its own ignored run-root `feedback/`. Create the file only when recording an observation. Each entry records a stable `<assignment-id>:<sequence>`, actor/role, run and ticket, observation, impact, affected instruction or tool, and optional suggestion. Preserve originals; silence is neither a report of no friction nor a delivery blocker. Do not track missing files or invent entries.

When suggesting a fix, use the [factory blocker questions](../software-factory-orchestrator/references/engineering-constitution.md#diagnose-the-class-of-failure) to distinguish a missing decision from mechanics the factory should handle. Keep the suggestion optional and separate from observed facts.

Keep feedback out of reviewed bindings and fresh-review inputs, including links. A reviewer may write only their own feedback. Dispatched participants do not create, number, or implement proposals. Do not record secrets.

Hand original feedback paths to the factory. Without a parent, follow [feedback and resume](../software-factory-orchestrator/SKILL.md#feedback-and-resume) and the project constitution and PI template.

### Review and fix routing

Name the decision the existing gate or scope must make (for example, test validity, execution safety, or implementation acceptance), the applicable criteria, and the observation needed to decide it. Keep all required checks for that decision in scope; naming a decision does not add a gate, replace a required approval, or authorize execution. A blocking finding names the affected criterion, gate or safeguard, what cannot advance, and the observation that would resolve it. Reviewers do not reopen unrelated decisions without identifying a changed dependency or concrete contradiction.

Before routing a newly raised finding as mandatory work at any review gate, the orchestrator applies the [lifecycle disposition](../socratic-requirements-intake/references/application-lifecycle-policy.md#decide-before-expanding-design) and records it in the current round with the original finding reference. Do this before adding a blocking test, fix, or dependency, including on a rejected plan. Route required work at the earliest necessary milestone; keep it in the plan if required only for a later milestone. For safe out-of-scope work, [file or link a follow-up](#sequence-proof-and-verification) without holding the current milestone on the follow-up or its tests. If a commitment is disputed, link the existing owner-question handoff (or ask directly if standalone), hold dependent work only, and do not mark the disputed requirement satisfied.

Preserve the original verdict. Record your judgment of every rejecting verdict once, with `review dispose` and the original finding references: a disputed timing or scope on unchanged inputs, a genuine artifact defect, an incomplete binding, a missing publication or a real external hold. The verdict's `next` in `objective inspect` `reviews` then names the route; an untriaged rejection asks for this judgment and does not block the ticket. A dispute asks the existing review seats once more on the same binding; never treat the disposition, triage or a follow-up as approval. If the same artifact and binding are rejected again after a dispute, the owner adjudicates: block with the decision, and do not request another review. For changed inputs, renew only affected reviews. Give the fresh seat clean current inputs, not the original rejection or round record. Follow [dispose of a rejecting verdict](../../../docs/ticket/reviews.md#dispose-of-a-rejecting-verdict).

On full, Reviewer A receives requirements, the current scoped artifact and technical evidence, plus relevant original prior findings, fix files and decisions. Start Reviewer B in fresh context with **only** requirements, the current scoped artifact, current technical evidence, and the shared lifecycle policy with the current stage, core outcome and operating boundaries. For scope and ownership review, include the relevant sibling acceptance criteria and ownership as current requirements and relevant existing implementation evidence, all explicitly allowlisted and bound to exact revisions or digests. Supply clean excerpts when a complete ticket or reachable link would expose review history; preserve source bindings. Provide clean, version-bound lifecycle context without links to review history. Do not provide orchestration indexes, prior verdicts, fix narratives, or any attachment or reachable link that exposes them. Inspect links transitively before dispatch: if a current outcome links to review history, provide the bound current artifact and evidence directly, without the outcome wrapper; if those inputs expose history, obtain clean scoped inputs before dispatch. Neither reviewer gets the other's current verdict; each writes a separate file using [review-verdict.md](templates/review-verdict.md).

On full runs, keep one contextual A writer per run, ticket, canonical gate and scope. Check `objective inspect RECORD` for ticket-wide `reviews` before interpreting implementation actions as permission to advance or block: each pending gate decision has one status and one `next` action, with its actor. Each reviewer's budget is its own prerequisite (`budgets`), never its peer's or a producer's; follow [pending reviews](../../../docs/ticket/reviews.md#pending-reviews). Follow [review recovery](../../../docs/ticket/reviews.md#recover-a-contextual-review). Reconcile existing originals before submitting more work. An eligible replacement receives the same allowed context and gives a new attributed verdict on the current binding. B always starts a new session with a clean packet; these instructions do not enforce worktree isolation.

Keep one accountable author for a coherent slice and its corrections where the existing role and write scope allow. Route original rejection files, the rejected artifact, and current evidence to that author or the designated non-reviewer fixer; corrections to approved tests always use the Test Correction Gate and its Test Fix Agent. Use [agent-outcome.md](templates/agent-outcome.md) for fixes: require finding IDs or original verdict references, the scoped fix and applicable reruns. For architecture fixes require the corrected architecture handoff. For test fixes require a new test matrix with applicable baseline evidence; for plan-only fixes require the revised bound plan without a RED rerun. Keep retry files separate.

For each affected full gate obtain both verdicts on the same corrected decision and binding; A gets relevant original findings and fix outcome, B a fresh clean packet. Light requires one independent verdict. Renew only affected approvals: launcher-only execution/evidence fixes need the reviews relying on that evidence, not unchanged architecture. Never combine stale and current seat verdicts.

## Start and Light Path

After intake and preflight pass use `factory --root ROOT run init RUN TICKET` for a standalone pin (add `--planning-root PLANNING` for separate planning), or `run init RUN TICKET --record RECORD --owner ID` for a factory pin with no brief yet. Check the generated [ticket brief](templates/orchestration-brief.md) against the intended checkouts, branches and versioned intake. Never edit `ticket-run.md` directly or reinitialize an existing brief.

**Both light and full:** before moving to `In Progress`, starting work or dispatching, the current owner runs `factory --root ROOT run brief RECORD --body FILE`. Use a scratch UTF-8 Markdown file outside the guarded records, without frontmatter. Supply only judgments:
- Preflight: readiness, planning gate, write/test capabilities and independent review availability.
- Authority: confirmed scope and separate commit, push and PR permissions with targets or explicitly disabled.
- Acceptance/proof plan: targeted checks for light; for full, map requirements and scenarios to blocking milestones, rationale and smallest proving observations or link the staged plan.

Then use `factory --root PLANNING ticket transition SLUG ID --to 'In Progress' --authorize --reason TEXT --preflight` (include `--allow-pi` when separately authorized; use ROOT for shared planning). Keep run evidence local and project changes tracked. For follow-up decisions or after handover, the current owner appends changed judgments with the same `run brief` command before affected work. An identical retry for that owner and attempt adds nothing. Use `run route` separately for routing decisions.

On resume, verify the recorded root and original dispatches, outcomes and bindings before reusing any approval. Repair links to a validated original rather than dispatch again; stop for inspection on ambiguous submission or a missing or changed required original.

On **light**, dispatch the implementer with the ticket and acceptance criteria, scoped work paths and targeted checks. Use one [agent outcome](templates/agent-outcome.md) per implementation round for the exact final diff and verification evidence, including affected docs. Apply the [execution boundary check](#execution-boundary-check). For new or changed behavior, observe the expected RED before production changes and GREEN afterward. For existing behavior or other non-behavior changes, record the passing prerequisite or supplemental evidence or other targeted check and why RED does not apply. Link existing design guidance or a short handoff if needed; add no full-path stage files.

Dispatch one independent reviewer per round with the acceptance criteria, final scoped diff and test evidence, linked from the implementation outcome. Require one [review verdict](templates/review-verdict.md). Route original rejection files through the fix loop and suspect tests through the Test Correction Gate. Close only after current approval and targeted verification.

For the private-preview exception, follow [external verification and replay](#external-verification-and-replay), and include evidence that the boundaries held and the journey replayed on the approved target in the same independent review. Do not add full-path milestone files for it.

Record the light implementation checkpoint after GREEN and independent approval; then proceed to closure.

## Full Path

Load `project-architecture-design`. Run architecture, test and implementation gates with contextual reviewer A and fresh reviewer B at each gate. Use a separate documentation gate with both seats only for a distinct material documentation decision; otherwise review docs or the no-docs rationale in implementation review.

Record the start checkpoint after intake/preflight and each full milestone only after its gate passes. Apply the Git workspace skill's authorization and empty-checkpoint rules throughout.

By default, Milestones 2 and 3 run once for the whole ticket. Use [staged test-first gates](#staged-test-first-gates-full-only) when the original baseline cannot expose meaningful behavioral RED for a required scenario, or when the approved contract permits a safe, independent functional slice before later required operational slices. Do not use staging to omit prerequisites or waive acceptance.

A valid publication receipt does not prove the author or fixer did the assigned work. If a claimed `COMPLETE` handoff omits that work, do not accept it. Once authorized and certain the writer cannot act, use `dispatch settle DISPATCH --authorized --reject-incomplete --writer-inactive --digest SHA --reason TEXT` with the `handoff validate` outcome digest and specific omission. Preserve the original and apply the normal retry rules. This is not a reviewer override.

### Milestone 1: Architecture Approved

1. Dispatch the architect with requirements, relevant decisions and current living docs. Require `project-architecture-design`; authorize only the affected docs under `obsidian-vault/docs/<project>/` and the assigned handoff/evidence. Write the proposed handoff as the outcome (common [outcome fields](templates/agent-outcome.md) plus the [architecture references template](../project-architecture-design/references/templates/ticket-architecture-references.template.md)), linking living docs.
   For scope and ownership review, bind and allowlist the relevant sibling acceptance criteria and ownership plus existing implementation evidence for both reviewers. Apply the fresh-review restrictions above; if no relevant siblings exist, record that determination.
2. Review the bound living docs and proposed handoff against requirements. Route an unresolved implementation blocker as written, never as approved; use the Blocked Gate when it prevents safe progress.
3. After both approvals, apply Architecture References, Implementation Handoff and the architecture-ready checklist to the tracked ticket without changing the approved meaning or duplicating living docs. Pass the original handoff and both verdicts to downstream authors through their local dispatches; do not link ignored run files from the tracked ticket. Record the architecture checkpoint.

### Milestone 2: Tests Approved / Baseline Verified

Open test author and fixer rounds only after architecture approval. Open slice rounds only for IDs in the current approved plan. Check generated `approved_inputs` before launch, including the approved plan and previous GREEN for dependent slices. Renew production on changed approvals. Bind the whole-ticket `baseline_revision` and `proof` as in [gates](../../../docs/ticket/gates.md#bind-and-advance); implementation and closure must use that baseline.

1. Dispatch the test author with the requirements, approved architecture handoff/living-doc bindings and pre-change production revision. Authorize only scoped tests and assigned outcome/evidence files.
2. Require the per-round [test matrix](templates/test-matrix.md) as the outcome: exact test revision/diff, acceptance mappings and bound evidence under the [execution boundary check](#execution-boundary-check). Require observed RED for new or changed behavior, or passing prerequisite or supplemental evidence where the baseline already has the behavior. The sole exception to RED for new behavior is the [Full staged Not Applicable decision](#staged-test-first-gates-full-only), reviewed on the exact slice binding with successful predecessor setup and absence evidence. Setup failure cannot advance the gate. If rejected, route the original verdicts to the Test Fix Agent and retain the new matrix and its approvals separately.
3. Record the tests checkpoint under the Git workspace skill's RED rules wherever RED applies, preserving approved RED evidence even if a standalone failing commit is not permitted. Do not edit the matrix to add GREEN.

### Milestone 3: Implementation Approved / GREEN Verified

Open each `code` author/fixer round **after** the corresponding whole-ticket or slice test gate passes. `dispatch prepare` pins `approved_tests`; inspect again before launch. A changed decision or verdict requires fresh production against the renewed approval, not just later review. Keep the brief owner separate from all implementation writers, including carried work. After escalation isolate preserved changes and reapply only approved scope.

1. Dispatch the implementer with requirements, the approved architecture handoff and living docs, and the approved test revision, original test matrix, bound baseline decision and supporting evidence, and **both original test verdicts**. Authorize scoped production files and ordinary affected docs, not approved tests. For suspect tests, use the Test Correction Gate.
2. Require an [agent outcome](templates/agent-outcome.md) with the exact scoped diff and GREEN/other results from targeted tests and the relevant suite. Include ordinary affected docs or the no-docs rationale in the same binding and decision. Apply the execution boundary check. Review the diff, approved tests as technical inputs and current check evidence. Route original rejections to the Code Fix Agent.
   If this ticket owns replay, follow [external verification and replay](#external-verification-and-replay) on the approved pre-review target and bind the retained replay evidence to the same code review as the offline outcome. If that target is no longer usable, use the Blocked Gate as applicable and obtain approval for a suitable replacement. Do not use a release target before its deployment and review authorization allows it.
3. Record the GREEN implementation checkpoint only after both code approvals.

#### Staged test-first gates (full only)

1. **Approve the whole test plan before production changes.** Use the planning section of the existing [test matrix](templates/test-matrix.md). Map every acceptance criterion and required safeguard to a slice, its real boundary and prerequisite, and the expected baseline route under step 2. Identify cumulative checks, replay, and safeguards required before enablement. Reviewers must verify that each slice can pass under the approved contract without later behavior. Both test reviewers must approve the exact plan in a `tests` round marked plan-only. That approval supplies no execution evidence and authorizes no implementation. Use the Architecture Drift Gate if approved architecture changes.
   Plan which checks must block the first controlled proof, enablement, or closure under [proof and verification sequencing](#sequence-proof-and-verification). Both seats require the plan to show the concrete harm or false conclusion prevented by any check that blocks earlier proof. Approving the whole plan before production edits requires mapping later required checks, not executing them or producing their RED before an independent earlier slice. If that earlier proof depends on a check for safety or validity, verify it first or include it in the same slice. Apply the existing baseline, RED and review rules when each affected slice is reached. Map cumulative-only checks such as whole-ticket replay to the exact final delivery binding rather than inventing a slice baseline. This does not waive the baseline rules for new or changed behavior in a slice.
   Apply the [finding disposition rule](#review-and-fix-routing) before adding a prerequisite or routing a plan rejection. If a rejection needs scope confirmation, hold the affected decision while awaiting it. If a plan change is warranted, have a non-reviewer revise it and bind the revised inputs for both seats. If the current plan is correctly scoped, preserve its bytes and binding and the original rejection; do not dispatch a fixer. In either case obtain two current verdicts in a later plan-only `tests` round using the existing retry and seat rules (on Herdr, contextual continuation uses the later round). Keep checks required by later milestones in the plan, not in unrelated earlier slices.
2. **Require an approved baseline decision for the current slice.** Apply Milestone 2 per slice, using the original production baseline for the first and the exact prior approved GREEN commit or immutable artifact binding for each later slice. Use the decision below; if it changes the approved plan, reapprove the plan before affected work. Both reviewers must independently approve the same slice binding: slice ID, approved plan, exact pre-slice production baseline, scoped tests and supporting evidence. Use clean version-bound current inputs (a source-bound plan excerpt if needed); keep prior verdicts, fix narratives and orchestration indexes out of the fresh seat's packet.
   - **Runnable predecessor:** Show setup succeeds before the targeted assertion runs. Use behavioral RED for new or changed behavior, or passing prerequisite or supplemental evidence where the behavior is already present. An existing broader entrypoint counts if it can reach the intended assertion. Combine inseparable behavior and safeguards under a broader RED when that path exists.
   - **Genuinely new executable boundary:** First record successful applicable predecessor setup. Retain commands, loaded revision, build/configuration and relevant prerequisite results for the intended invocation and plausible broader entrypoints. On that binding, show that the intended executable boundary is absent and no legitimate broader existing entrypoint can reach the assertion. Unknown or unrun setup cannot establish absence. Bind these observations, the exact test contract and the runnable candidate setup plan (build and launch commands, prerequisites, approved isolation, assertion and retained evidence) in the slice test matrix. Both test reviewers must approve the same binding before scoped production edits. Record predecessor evidence as **Not Applicable** and predecessor behavior as **not run**. Do not change unrelated callers or authorize untested scaffolding to manufacture a baseline.
   - **Failed setup or no safe proof:** Missing tools, bad config, unavailable dependencies or incomplete setup are blockers, not RED or Not Applicable. Correct setup or the plan and re-review affected inputs; use the Blocked Gate if no safe proof path can be established.
   - **Behavior already retained:** when a later slice's approved tests classify their baseline `existing` on exactly the approved GREEN candidate of the previous slice, that candidate may already be the implementation. Prepare `dispatch prepare ... --verify-retained --check FILE` for the code slice instead of asking an author to manufacture a diff. The objective decides whether it may: `dispatch prepare` refuses with the cause (`no_retained_candidate`, `contradictory_source`, `candidate_drift`, `change_requested`, `objective_held`, `verification_refuted`) and binds the candidate it admits as `verify_retained`; reservation and acceptance ask again (`dispatch_stale` names the cause). The worker writes nothing and completes only on an observed pass of the unchanged candidate; a failed run is `NO_PROGRESS` citing it, recorded `stalled`, after which the objective's action is `implement`. Bind the code slice with `revision` and `baseline_revision` both that candidate and cite the observed run's output as GREEN. The writers of the retained candidate do not review it. `objective inspect` reports `verifyRetained` for the objective before you prepare: whether it may verify, and whether the budget first `requires` a recorded `strategy` or the owner's `reset_decision`. While a verification is eligible the ticket cannot be blocked; `block-ticket` names the route. An earlier `NO_PROGRESS` for behavior that was already there recovers the same way, with no reset of counters and no edit of originals ([recovery order](../../../docs/recovery/upgrades.md#recover-a-stalled-ticket-whose-behavior-was-already-retained)).
3. **Approve GREEN before dependent work.** Apply Milestone 3 to the current slice, except that the whole-ticket replay is required only at the final cumulative code review. Intermediate reviews require slice-specific GREEN, affected regression checks, and both code approvals. The implementer may build a real prerequisite for a later slice only as part of the currently approved behavior; it may not implement the behavior the later test is meant to drive. Unfinished capabilities must remain inaccessible on real targets until required safeguards and enablement approvals pass. A rejection, missing verdict, or stale binding cannot advance a dependent slice.
   For an approved Not Applicable slice, require observed GREEN through the actual built entrypoint on the exact candidate, using the approved test and setup, plus passing checks of affected existing entrypoints and both independent code approvals. The baseline decision does not waive setup, isolation, safeguards, enablement or required external replay.
4. **Close on the complete ticket, not a slice.** Reuse `tests` and `code` gate names and unique rounds; record scope in each dispatch and round record. Both cumulative code reviewers must approve the full ticket diff, approved tests and cumulative evidence against the same exact delivery binding, including required observed replay on the approved target. Preserve fresh-context and evidence rules. Reuse the last slice's review only if it meets all these requirements. Then apply Milestone 4 only if required and proceed to closure. Do not mark `Done` while a required criterion, safeguard or replay lacks accepted evidence.

On resume, record any switch to staged gates and approve the plan before new production edits. Keep preserved production changes isolated from the pre-slice baseline, including after escalation from light. Reapply only the current slice's production changes after both reviewers approve its bound baseline decision and supporting evidence; do not let later behavior enter that baseline. Retain prior originals; reuse approvals only where their exact artifact, evidence, and scope still match. A previously rejected or partial test matrix is not an approved slice. See the [staged worked example](references/worked-example.md#full-staged-private-telegram-wake).

### Milestone 4: Separate Documentation Decision (when required)

1. Record the distinct material decision that implementation review cannot settle, such as a separate publication or operator-policy decision. Do not dispatch this gate for ordinary docs or a no-docs rationale.
2. Open documentation author or fixer rounds only after `code/ticket` (staged: `code/cumulative`) passes. Check `approved_inputs` before launch. Supply requirements and the accepted implementation revision and outcome. Renew production on changed approvals. Authorize only affected docs and assigned outcome/evidence files. Review against the named decision and implementation; route rejections to the Documentation Fix Agent. Renew affected approvals if implementation inputs change.
3. Record the documentation checkpoint only after both approvals.

### Closure (Both Paths)

1. Use targeted checks for light; on full, run final integration verification (tests, lint, typecheck and build as available).
   For a delivery ticket that owns replay, require accepted [replay evidence](#external-verification-and-replay) on the approved target for the exact delivered revision. Review it through the existing light final or full implementation gate; if final verification changes the reviewed binding, renew affected approvals. A prerequisite can close on its own accepted evidence without claiming the increment was demonstrated.
2. Recheck final content against accepted originals; reopen only affected gates on change. Run `closure prepare` ([factory closure](../../../docs/factory-closure.md)): it derives the exact revision, bindings, checks and required rounds and publishes the [Final Verification Report](templates/final-verification-report.md) as the next immutable revision linked from the brief. Give it the actual commands, results and blockers as the body; do not publish the report again with `artifact publish`. Then run `factory --root ROOT closure check MANIFEST`; independently judge coverage and authorization.
3. Only after final checks and current approvals use `factory --root ROOT ticket transition SLUG ID --to Done --authorize --reason TEXT --manifest MANIFEST` (plus `--allow-pi` when separately authorized). Retry failed handoffs while safe recovery is available; use the Blocked Gate for durable impediments.
4. At run closure, use `development-log-maintenance` to record durable changes or decisions in one concise `DEVELOPMENT-LOG.md` entry, not one per milestone. Skip read-only exploration that produces neither.
5. Record the closure checkpoint through `git-workspace-delivery`. Then hand off the verified branch to that skill for authorized push/PR creation or local-only delivery. Record Git delivery separately from `Done`; lack of publication permission alone does not block verified completion. Neither skill merges.

## Special Gates

Before replacing approved work record `run route RECORD --mode MODE --reason TEXT` with `--test-correction`, `--architecture-drift`, or both. This pins the affected approved decisions, not production rounds. Retain their paths and bindings in `superseded_rounds` in recorded order. Initial work without a prior approval still needs the applicable correction procedure and its first approvals; never invent a superseded decision.

For staged test correction add `--correction-scope slice-02` (use the earliest affected slice) or `--correction-scope plan` for the plan itself. Renew that decision and its dependents in plan order. Keep unaffected predecessors and the unchanged plan. Do not assign or accept additional producers or verdicts for frozen approvals, including replacements retained on escalation.

Use a new `fixer` round after recording drift or correction, except for unchanged plan-only reapproval. Bind changed artifact bytes and applicable reruns as specified in [reviewed content](../../../docs/ticket/gates.md#reviewed-content); renaming inputs or adding provenance is not a correction. Keep historical reviewers off fixes to the same work and implementers off test fixes. Complete corrections before dependent production or escalation. Retain `superseded_rounds` through escalation and complete every stronger gate.

### Test Correction Gate

Before creating the first review designate the retained test diff (also on light), plan or architecture handoff as `technical_artifact`, separate from requirements and logs. For a missing historical designation, rebind the unchanged candidate in a new round; never edit originals. Use only the latest attempt per seat. A rejected implementation does not erase an earlier approval of unchanged tests. Record that approval with `--test-correction` before replacing them. Before first approval, use an independent fixer and fresh baseline proof without claiming a superseded decision.

Enter when an approved test or a test already used as RED evidence is suspected wrong. Stop affected implementation; do not bypass the gate by editing the test to make GREEN pass.

Rules:

- Implementer must not change the test.
- Orchestrator records the contradiction.
- Dispatch the Test Fix Agent with the recorded contradiction, bound tests, original baseline evidence and relevant verdicts. It evaluates the issue and changes tests only if valid, writing a new test matrix on full or a shared fix outcome on light.
- Re-verify the corrected test against the exact pre-change inputs before resuming implementation. Require expected RED or the applicable passing predecessor evidence. For a Full staged Not Applicable decision, repeat the staged baseline decision against the corrected assertion, rebinding setup evidence and the exact test contract. If the corrected test can reach a regression assertion on an existing boundary, require observed RED. On full, both test reviewers must re-approve the new binding; do not reuse superseded verdicts.
- The implementer may fix production code while retaining corrected tests. Rerun GREEN and renew final review on light or both code approvals on full. On light bind the test fixer's baseline proof and the latest producer's setup and behavior evidence for the final candidate; cite each for its own checks.

### Architecture Drift Gate

Enter when implementation reveals approved architecture is invalid.

Rules:

- Implementer does not improvise design.
- Dispatch the Architect Revision Agent with the original handoff, bound docs and recorded drift. It writes a new architecture outcome through `project-architecture-design`.
- Both architecture reviewers re-approve under the normal review routing.
- Apply the approved handoff and update dependent tickets/docs/tests as needed; renew affected approvals before continuing.

### Blocked Gate

**Factory ticket owners:** Before returning `BLOCKED`, even on early failure after ownership but before ticket start, use `factory --root WORKTREE assignment block-ticket RECORD --attempt N --body FILE [--evidence FILE]` for the assigned attempt. This publishes the [blocked report](templates/final-verification-report.md) and ticket outcome together; never substitute chat, a question or a bare outcome. If publication fails, report the failed handoff, not success. Before start preserve intake status as above; after start also follow the actions below.

Enter after work has started when a phase cannot safely continue without a decision, dependency, required capability, or review/test evidence that cannot be recovered in the run. A rejection with an actionable fix or an invalid handoff with a viable retry leaves the gate open, not the ticket `Blocked`. Apply [retry routing](#retry-routing-and-bounded-model-escalation) before another attempt; stop only the affected work and its dependents while already authorized independent work can safely continue.

Actions:

1. Record blocker details in Implementation Handoff or Notes. Then use `factory --root ROOT ticket transition SLUG ID --to Blocked --authorize --reason TEXT` with that exact durable reason; include `--allow-pi` for separately authorized PI work. Do this before step 3: `block-ticket` refuses a started ticket that is not `Blocked` (`blocked_status`), because no one can transition it after the owner is released.
2. If ticket write access is lost, report that Blocked could not be persisted and who must record it. A factory ticket owner then keeps its execution and asks the factory orchestrator with `question create`; it does not end its turn without a handoff, since `block-ticket` waits for the Blocked ticket.
3. Publish a `BLOCKED` report revision via `assignment block-ticket` for factory tickets or `artifact publish` for standalone runs. On resume preserve it and publish the next numbered revision for renewed verification. Link the original blocked worker outcome in its round record and the Final Verification Report; record the unresolved prerequisite, last verified behavior, and what materially different action, decision or observation would unblock the gate. If the worker could not write, record the failed handoff without creating an outcome on their behalf.
4. If this ends the run, log durable changes or decisions at closure as above. Record any durable blocker status through the Git workspace skill; do not publish blocked work as a verified delivery PR.

## Output Artifacts

Keep dispatches, outcomes, immutable artifact/evidence captures, brief, round records and every verification report revision with its attachments under the pinned, ignored delivery root. Only the latest report controls disposition. Keep optional feedback at its assigned ignored root. Do not stage local records or rewrite historical runs; complete active runs on their original workflow. Light uses a `final` round with one independent review lane and no separate full-path milestones.

## Supporting Files

- `templates/orchestration-brief.md`
- `templates/agent-dispatch.md`
- `templates/agent-outcome.md`
- `templates/review-verdict.md`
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

## Final checks

Recheck semantic coverage, independence and actual replay yourself. Use `closure prepare RECORD --body FILE --passed CHECK EVIDENCE_PATH ...` for the [completed report and closure manifest](../../../docs/factory-closure.md#closure-json-and-retained-report); do not assemble hashes or gate history. Use `closure check` with the returned manifest before an authorized `ticket transition ... --to Done --manifest MANIFEST`. Record durable changes once at run closure; verification is not a merge or authorization for Git publication.
