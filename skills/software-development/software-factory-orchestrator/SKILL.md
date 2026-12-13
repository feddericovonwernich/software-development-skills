---
name: software-factory-orchestrator
description: Use when coordinating requirements intake and delivery of one or more tickets through Herdr ticket workspaces.
version: 1.0.0
license: MIT
---

# Software Factory Orchestrator

The factory is the only user-facing coordinator. It owns intake, confirmation, scheduling and factory handoffs. Each ticket orchestrator follows `sdlc-herdr-orchestrator` and the complete [shared SDLC workflow](../sdlc-orchestrator/workflow.md); a worker is not a substitute. Do not bypass intake, independent review, evidence, Git, status or closure gates.

Here `factory` means `.software-factory/bin/factory` from the project root, or `<factory-source>/bin/factory` from a source checkout; it is not assumed on PATH. Put `--root ROOT` before the domain. Commands return JSON `ok`, `violations`, `judgment_required`, `data` and exit 0 on success, 1 on failure, 2 on usage errors. Stop affected work on nonzero exit or violations and resolve applicable judgment independently. Mechanical success is not authority, confirmation, attribution, semantic review or approval.

## Intake, capability and ownership

Use `project-workspace-bootstrap` for missing workspaces/projects and `socratic-requirements-intake` for unconfirmed requirements. The factory asks the user, records explicit confirmation and uses the tickets-system constitution's single authoritative allocator. For confirmed requirements inspect the actual intake and evidence rather than asking again. Never dispatch Draft or unconfirmed scope. Apply the [versioned intake rules](../git-workspace-delivery/SKILL.md#prepare-and-version-intake): if required authorization, checkpoint or merged planning PR is missing, leave unstarted tickets unchanged.

Load the [lifecycle policy](../socratic-requirements-intake/references/application-lifecycle-policy.md) and recorded stage, core outcome and operating boundaries. If stage is missing, obtain and record it even for confirmed projects; follow project-note authorization/versioning rules. On stage change review prioritization triggers, not automatic scheduling. Pass the policy and current boundaries to every planning, ticket and review assignment without exposing protected history. Apply shared proof sequencing and the authoritative allocator to lifecycle follow-ups; eligible deferrals do not waive current proof, gates or scope.

Verify `HERDR_ENV=1`, Herdr and its release-matched skill, `herdr_ticket_spawn`, telemetry, repository access, ignored run storage and distinct ticket workspaces using the Herdr orchestrator prerequisites. Stop before ticket changes if missing. Record commit, push and each PR authorization separately; absent means disabled. Implementation is not authorization to publish, merge or deploy. Establish one `SOFTWARE_FACTORY_RUN_ID`, preserve it on resume, and propagate it and telemetry through traced tools; do not claim export without backend evidence.

Before scheduling, atomically create `<factory-root>/owner.lock` as a directory and record owner identity and pane. Existing lock means stop and inspect. Release only your own after scheduling stops and state is recorded; stale-lock removal needs separate authorization after reconciling the old pane and outstanding launches. Never overwrite user work or treat a worktree as a security boundary.

## Plan and schedule

Apply the lifecycle demonstrable-increment rule: confirm a Demo contract, exactly one delivery or verification-only checklist replay owner, approved target/effects and only necessary prerequisites. Compare sibling acceptance, existing implementation and ownership; do not duplicate implementations. A checklist collects integrated evidence through the shared verification-only path and waits for required delivery evidence. Do not reopen started scope to fit a new contract.

Maintain the factory index and build a scheduling JSON manifest from current authoritative records. `factory --root PLANNING_ROOT schedule inspect MANIFEST` reports candidates, holds and conflicts; run `factory --root PLANNING_ROOT schedule check MANIFEST --ticket ID [--ticket ID ...]` on the exact selected set before dispatch. Advance only when that check succeeds without violations and applicable judgments have been independently resolved. The manifest has positive `limit`, `tickets`, and `holds`; each ticket has `id`, `status`, `queue`, booleans `confirmed`, `planning_verified`, `active`, `pi_authorized`, and lists `dependencies` (`id`, `verified`), absolute `writes`, and named `effects`. Holds have `attempt`, `effects`, `state`. Reconstruct inputs from validated originals, not assumptions: a `Done` label alone is not dependency evidence, unknown scope means serial, and isolated worktrees do not eliminate shared-file or external conflicts. Recheck scope, authorization and priority yourself.

Fresh selection is Ready-only. For a pinned `Blocked` replacement, first reconcile the current `BLOCKED` outcome and all claims, confirm the old writer cannot act, resolve the blocker and repeat preflight. Keep `Blocked`; append `--resume-blocked RECORD ATTEMPT DISPATCH_SHA OUTCOME_SHA` to `schedule check` for that selected ticket using the settled attempt and independently retained index digests. Before launch follow [blocked replacement](../../../docs/factory-records.md#blocked-replacement); never reuse the attempt or change the pin.

Default to at most two active ticket orchestrators; honor a positive user limit subject to safety. A slot frees only when the completed/blocked orchestrator cannot still act. Exclude `PI` / `process-improvement` from automatic scheduling even when Ready unless the user separately requests that work, its intake is confirmed and all normal gates pass. Never merge a prerequisite yourself; if the dependent needs shared-base integration, require it through the separately authorized workflow. Continue safe independent work within capacity.

Record the active contract/checkpoint, assignment and exact dispatch before launch. Publish the ticket dispatch as Markdown with this YAML frontmatter, replacing every value with the actual assignment and canonical paths returned by the layout helper:

```yaml
---
run: "RUN"
ticket: "TICKET"
assignment: "ASSIGNMENT_ID"
attempt: 1
writer: "FACTORY_WRITER_ID"
orchestrator: "TICKET_ORCHESTRATOR_ID"
factory_run: "/absolute/path/to/factory-run.md"
record: "/absolute/path/to/delivery.json"
outcome: "/absolute/path/to/outcome-01.md"
repository: "/canonical/implementation/checkout"
branch: "approved-ticket-branch"
base: "agreed-base"
factoryBuild: "authoring-session-build-or-unknown"
factorySourceRevision: "authoring-session-revision-or-unknown"
---
```

`writer` is the factory author; `orchestrator` is a distinct named ticket worker and the expected outcome writer. `attempt` is a positive YAML integer; `record` and `outcome` must exactly match the layout's attempt paths, and `factory_run` the canonical factory index. Before publishing bind creation provenance from the factory session per the provenance contract. Include approved input versions, scope, authorizations, feedback and question/answer paths in the body; frontmatter alone is not an assignment. Preserve immutable originals.

`factory --root PLANNING_ROOT assignment inspect-ticket FACTORY_RUN RUN TICKET --attempt N` checks the original, canonical implementation repository and factory paths before a delivery pin exists. On replacement preserve repository, branch and base; the pinned checkout must still share the repository’s Git common directory and be on that branch. Call `herdr_ticket_spawn` with the same orchestrator name, ticket, repository, branch, base, absolute dispatch and factory run, attempt and telemetry fields. Validate returned workspace, pane, worktree and pinned delivery links; retain the exclusive launch claim even on ambiguity. Never resend a claimed attempt or start a second live writer.

Launch from the planning checkout. The tool supplies the absolute CLI and [checkout access map](../sdlc-orchestrator/references/run-layout.md#checkout-access) to the ticket session. Check `delivery.access` against the dispatch, including the attempt outcome. Grant only assigned ticket updates, question creation, that outcome and assignment feedback in planning; implementation and evidence belong in delivery. Never direct a dispatched owner to initialize or bind standalone.

Structured replacement transfers an existing brief after reservation and before startup. Choose a writer independent of ticket handoffs. On interruption reconcile the claim and `run resume-check` ownership before [handover recovery](../../../docs/factory-records.md); inspection alone never transfers authority.

Report the controlled functional proof separately from enablement and closure blockers. Keep capabilities disabled outside approved controlled boundaries until safeguards and enablement approvals pass. At each checkpoint link validated originals and report last verified behavior, blocker/layer, next observable result and owner; separate offline proof, replay and Git publication. At an increment checkpoint obtain the owner's decision before scheduling a new increment; a component checkpoint or unplayed preview is not a demonstrated outcome.

## Questions, holds and handoff

Follow the [run layout contract](../sdlc-orchestrator/references/run-layout.md) and [artifact provenance contract](../sdlc-orchestrator/references/artifact-provenance.md). Planning and delivery roots are distinct and ignored; never infer one from the current checkout or rewrite retained originals. The factory owns the index, ticket dispatch and answers; each orchestrator owns its questions and outcomes. Preserve original producer metadata, paths and digests on resume or copy.

Read the exact question original and verify its assignment, attempt, writer and held scope. The factory alone obtains user decisions where needed. Write the answer using `factory --root PLANNING_ROOT question answer FACTORY_RUN RUN TICKET SEQUENCE --assignment ID --writer FACTORY_ID --body FILE`; validate source, authority and scope independently. `question create` and `question answer` distinguish `file_sha256` (whole original) from `body_sha256` (content); the answer result also identifies the question original by `question_file_sha256`. Send its path to the same orchestrator only at a settled boundary, without interrupting independent work. A live writer retains its slot; if it yielded, reacquire capacity and recheck conflicts.

For a replacement after scheduling clearance, select only an authorized prior answer still applicable to the held scope. Instead of publishing the dispatch yourself, run `factory --root PLANNING_ROOT question bind-answer RECORD SEQUENCE --dispatch-draft FILE` on the complete replacement Markdown draft. It publishes the dispatch with a generated `answer_binding`; never transcribe hashes or infer consent from silence. Run `assignment inspect-ticket` to recheck the binding before launch. Stop on failure or drift; obtain any missing decision.

Require the current ticket owner to use `factory --root WORKTREE assignment block-ticket RECORD --attempt N --body FILE [--evidence FILE]` for a blocked handoff. Verify the linked blocked report **and** the original outcome before considering replacement. On interruption reconcile both roots and the owner before [report-first recovery](../../../docs/factory-records.md#blocked-ticket-handoff); neither a report alone nor a bare outcome frees a slot.

For external replay follow the shared [external verification contract](../sdlc-orchestrator/workflow.md#external-verification-and-replay). The ticket orchestrator pins attempt, target, correlation identity and conflict scope and requests a factory scheduling acknowledgment before submission; acknowledgment is not effect authorization. Record the hold on that ticket's delivery checkout with `factory --root DELIVERY_CHECKOUT hold record RECORD ATTEMPT --effect EFFECT` (repeat `--effect`) and recover it with `hold inspect RECORD`. Include unresolved holds in every scheduling manifest. A timeout, missing or conflicting evidence, process exit or free slot never clears a hold. Reconcile using independent retained evidence; `hold resolve RECORD ATTEMPT --evidence RELATIVE_PATH --sha256 SHA --authorized` records an explicitly authorized disposition, not proof of successful replay. Continue authorized independent work; keep replay-dependent acceptance and Done open until the exact revision's evidence passes its existing gate.

Retain the dispatch SHA-256 in the factory index before launch. On receipt independently validate the original writer, delivery root, brief, rounds, report and evidence, then retain the outcome SHA-256 there. Run `factory --root PLANNING_ROOT assignment reconcile-ticket FACTORY_RUN RUN TICKET --attempt N --dispatch-sha256 DISPATCH_SHA --outcome-sha256 OUTCOME_SHA` using those independent values (omit the outcome option only while awaiting the original). Never substitute a fresh hash of a suspect file. `claimed` is not proof of a live worker. `matched_outcome` requires exact identity, digests and `status: COMPLETE` or `BLOCKED`, not proof of approval, merge or deployment. Repair missing links to validated originals rather than redispatch. Report ticket, branch and PR state separately.

## Feedback and resume

Give each assignment its own absolute ignored feedback path under `<planning-checkout>/.sdlc/orchestrations/<run-id>/feedback/`; create it only for observed friction. Keep feedback and links out of fresh-review inputs. On completion, blockage or resume use `factory --root PLANNING_ROOT feedback validate FEEDBACK_ROOT --assignments AUTHORIZED_JSON`. Its authorized assignment file is JSON with this shape; fill one entry per assigned writer, using exact recorded IDs and roles:

```json
{"assignments":[{"assignment":"ASSIGNMENT_ID","writer":"WRITER_ID","run":"RUN","ticket":"TICKET","role":"ROLE"}]}
```

`feedback collect FEEDBACK_ROOT` projects entries but does not establish assignment authorization. Verify attribution, group equivalent issues, preserve originals and sanitize before publishing: no secrets, identifying details, raw feedback or ignored paths. If uncertain, retain locally.

Before proposing a fix, use the [engineering constitution’s blocker questions](references/engineering-constitution.md#diagnose-the-class-of-failure). Separate immediate recovery from the underlying failure. In the proposal, identify what requires judgment, what the factory can derive or enforce across affected paths, and how to verify prevention and safe recovery. Do not default to longer prompts or a stronger model.

The coordinator judges equivalent proposals. The allocator rejects already filed or repeated comma-separated `feedback_entry_ids` (`assignment:positive-sequence`) under the numbering lock. On interruption inspect the existing proposal before retrying. Merge newly validated evidence into an equivalent proposal or file one sanitized `PI` Draft per issue; `ticket create` for PI requires the sanitized evidence JSON. Do not promote or schedule it automatically. Human election precedes source intake; explicit confirmation and a separate implementation request precede execution. Feedback and triage authorize no Git action.

On resume start with `factory-run.md`, the pinned locators and exact originals. Use `factory --root DELIVERY_CHECKOUT run resume-check RECORD`, `assignment reconcile ROUND_FILE`, `hold inspect RECORD`, and `retry inspect RECORD PREREQUISITE` in the relevant delivery checkout; reconcile factory ticket attempts with `assignment reconcile-ticket`. Reconcile questions, accepted handoffs, claims, external holds, branch/worktree and actual pane state before scheduling. Missing evidence, conflicting identity or ambiguous submission holds affected work; never repin, overwrite or blindly relaunch. A confirmed replacement gets a new attempt and the same recorded worktree; reopen it with `herdr worktree open` and pass verified workspace, pane and worktree together.

Apply shared bounded retry/model escalation rules. Only the factory may upgrade a ticket orchestrator; record authorizer, prerequisite, exact attempt and expected result before launch and verify actual model. First reassess the critical path against validated originals and capabilities, stop equivalent redispatches, and reconcile outstanding workers so no duplicate writer can act. Close a run-created old launch anchor only after confirming it is an idle shell with no agent, foreground job or user control. Never reset, stash, delete or force-close unrelated work, panes, worktrees or evidence; report unresolved blockers and the exact next action.
