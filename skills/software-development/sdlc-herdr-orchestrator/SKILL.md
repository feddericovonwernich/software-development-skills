---
name: sdlc-herdr-orchestrator
description: Use when delivering confirmed requirements tickets with agents managed through Herdr.
version: 1.0.0
license: MIT
---

# SDLC Herdr Orchestrator

Follow the complete [shared SDLC workflow](../sdlc-orchestrator/workflow.md): it is the single source for intake, light/full routing, gates, evidence, handoffs, retries and closure. Resolve its links relative to that workflow. Herdr transports workers; never use the runtime task/subagent tool for these assignments.

In this skill `factory` means `.software-factory/bin/factory` from the project root, or `<factory-source>/bin/factory` from a source checkout. Never assume it is on PATH. Put `--root ROOT` before the domain. Commands return JSON `ok`, `violations`, `judgment_required`, `data` and exit 0 for success, 1 for failure, 2 for usage errors. Stop the affected action on a nonzero exit or violations; resolve every applicable judgment independently. A successful mechanical check is not approval, authority, attribution or evidence sufficiency.

## Prerequisites and run

Before changing a ticket or controlling Herdr, verify `HERDR_ENV=1`, the `herdr` binary, required OMP tools, telemetry, workspace access and independent reviewers. Load the installed `herdr` skill; if absent, install with `npx skills add herdrdev/herdr --skill herdr` and load it. Compare with release-matched `herdr --skill` and follow its current help. If unavailable or incompatible, stop before ticket changes; after start use the shared Blocked Gate. Never control a session outside its managed pane. Herdr/worktrees are not security sandboxes.

When dispatched, use the launcher's absolute factory executable, not a presumed installation in the delivery worktree. Compare `SOFTWARE_FACTORY_DELIVERY_RECORD` with the dispatch; run `factory --root WORKTREE run inspect RECORD` and verify run, ticket, factory backlink and `data.access.dispatch`. Follow the [checkout access map](../sdlc-orchestrator/references/run-layout.md#checkout-access) in `data.access`, including its planning write limits. Only if the brief is absent, use `run init RUN TICKET --record RECORD --owner ID`. Stop on missing or conflicting pins; never initialize or bind standalone.

Standalone delivery uses `run init RUN TICKET --owner ID` or opens its recorded locator, then calls `factory_bind_delivery` with that absolute record once per orchestrator session, including resume, before telemetry or workers.

Before authoring, apply [boundary preflight](../sdlc-orchestrator/workflow.md#risk-and-capability-preflight). For Delivery, record `run route RECORD --mode light|full --predecessor present|absent --reason TEXT`. Use the returned mode and staging decision, not the proposed mode. A genuinely absent executable boundary requires staged review even for a small POC.

On structured replacement check `run resume-check RECORD`: `owner` must match your assignment. Stop on incomplete handover. Publish subsequent reports under your own ID; preserve prior revisions and ownership.

Only the factory contacts the user. For a factory ticket use `factory --root PLANNING_ROOT question create FACTORY_RUN RUN TICKET --assignment ID --writer ORCHESTRATOR --body FILE` for a question or blocker. Hold dependent work; continue only authorized work with independent scope/effects. At a settled turn boundary read the exact original answer bound by the factory to the replacement dispatch, verify identity, scope and authority, and apply only that answer. Never copy a digest into the dispatch.

After the authorized Done transition, publish the completed factory handoff with `factory --root WORKTREE assignment submit-ticket RECORD --body FILE`. Supply only the substantive Markdown summary, without frontmatter. Do not write the outcome directly. Before returning `BLOCKED` after factory ownership, even for early preflight failure, follow the shared Blocked Gate and run `factory --root WORKTREE assignment block-ticket RECORD --attempt N --body FILE [--evidence FILE]` for that attempt. Describe the blocker and recovery in the report body; evidence is a JSON array of capture records (default `[]`). Both report and outcome are required; chat or a question cannot replace them. Report publication failure as a failed handoff.

For a new or resumed brief, use `factory --root WORKTREE run brief RECORD --body FILE` to retain preflight, authority, acceptance and proof judgments. Keep body drafts in scratch. Never edit `ticket-run.md` directly.

## Dispatch and review

Use the returned `pane` for Herdr waits and reads. `name` identifies the assignment writer, not the live Herdr alias.

For authored text such as an architecture proposal or staged test plan, request `factory_submit_outcome` with `evidence_content`. No draft write is needed. If drafts or test sources are needed, authorize the `scratch_dir` returned by `dispatch prepare` and `factory_assignment_context`, not the protected round evidence directory.

Complete shared risk/capability preflight, including attribution, isolated fresh context and separate commit/push/PR authorizations. Record agent kinds, run identity and pane ownership. Use the [telemetry contract](../sdlc-orchestrator/references/telemetry.md); missing trace propagation or readiness leaves the affected gate open. Do not assume a pane or idle agent proves submission or approval.

1. Use the shared [round and dispatch commands](../sdlc-orchestrator/workflow.md#dispatch-receive-validate). Select inputs with `--inputs DRAFT` for production or `--review-inputs DRAFT` for a distinct review. Do not construct hashes or producer lists. Lanes are `author`, `fixer`, `verifier`, `contextual-a`, `fresh-b`, `independent`. Inspect with `factory --root ROOT dispatch inspect DISPATCH_PATH`. Never overwrite originals; reconcile an interrupted publication before a retry.
2. Apply the shared [pre-review handoff check](../sdlc-orchestrator/workflow.md#pre-review-handoff-check). Call `herdr_spawn` with only the absolute `dispatch` and `round_record` and its lowercase writer `name` (at most 32 characters, starting with a letter). The factory derives the model or reserved upgrade, gate, attempt, lane, scope, review pair and access manifest. Verify that the bound packet itself is appropriate. Never supply a manual pair or audit file. The tool exclusively claims the attempt before creating a pane. Preserve the claim on ambiguity; never resend or bypass tracing with raw worker startup.
3. Use OMP for all seats. A is contextual; B starts fresh with only the allowlisted current requirements, artifact, technical evidence and lifecycle context—no prior verdicts, feedback, histories or transitive links to them. Neither reviewer sees the other's current verdict. For A's later review call `herdr_review_continue` with only the new `dispatch` path. The factory verifies the predecessor verdict against its settlement and resolves the recorded live session. Never prompt A directly or reuse B. Inspect Herdr's native session identity, not pane titles.
   Each reviewer independently assesses criteria and evidence and chooses a verdict explicitly. Call `factory_assignment_context` and `factory_submit_verdict` directly, with literal Markdown findings. No shell interpolation, preset approval, custom scripts or manual copying of hashes or identity.
4. Wait with Herdr lifecycle commands and inspect actual writes. Save `factory --root ROOT handoff validate ROUND_FILE ASSIGNMENT ATTEMPT > "$SCRATCH/validation.json"` in the assigned `scratch_dir`. Review the complete successful JSON, original, permitted writes and technical evidence. Independently verify writer attribution from the session. Only then run `handoff accept ROUND_FILE ASSIGNMENT ATTEMPT --validation "$SCRATCH/validation.json" --writer OBSERVED_WRITER`. Acceptance is not approval. Use `review check ROUND_FILE --binding SHA` for the decision and require `gate check ROUND_FILE --binding SHA` before advancing. Preserve originals and all decision/binding distinctions.

## Recovery and retirement

Structured launch and continuation recheck `dispatch inspect` and call `dispatch reserve DISPATCH --digest SHA` under delivery and retry locks. Do not pre-reserve. Upgrades require startup with the reserved model, not unverifiable continuation. Follow the [shared retirement rule](../sdlc-orchestrator/workflow.md#retry-routing-and-bounded-model-escalation) for inactive claims or obsolete, never-submitted dispatches. Never remove claims or originals.

On resume run `factory --root ROOT run resume-check RECORD` and `assignment reconcile ROUND_FILE`; inspect original outcomes, claims, pending prompts, live Herdr state and the pinned brief. Claims and idle panes are not launch or approval proof. A timeout or ambiguous submission holds the attempt; never blindly retry or replace a live/ambiguous writer. Validate a matching original without reprompting. Use `retry inspect RECORD PREREQUISITE` and the shared retry rules: after two stalls stop equivalent retries, record a materially different action; only an authorized eligible upgrade may use `retry record` with its authorizer, model and falsifiable expectation.

For lost contextual A, validate the latest reservation, settlement and original verdict, confirm the old process is gone and Herdr shows no live agent, then use `herdr_spawn` with a new attributed assignment, `restart_from` and `preceding_verdict_digest`. On a same-round retry use a higher attempt; otherwise use a later round. For other recovery, retain the owner's canonical JSON `restart_approval` inside the delivery run: decision `approve_contextual_restart`, bound to `run`, `ticket`, `series`, predecessor assignment/attempt/reservation digest, new assignment/attempt/round/name/binding and dispatch digest; ordinals are strings. Supply any validated predecessor verdict digest even if settlement was interrupted. Conflicts or ambiguous ownership hold the seat. Reservations and settlements are not verdicts. Verify the active exact model before an approved retry; a requested model or pane readiness alone is not proof the startup guard ran. B always starts fresh.

A one-off worker can exit automatically after native submission and verified settlement. On a missing pane check the original handoff and receipt before diagnosing a failed launch. A missing pane alone proves neither submission nor failure. Retire remaining settled one-offs after preserving or rejecting their handoff and feedback; verify ownership and no user control before normal `/exit`. Do not interrupt working, blocked or ambiguous panes, close unrelated panes, delete workspaces/evidence, or claim telemetry export without backend proof. Preserve focus and follow the shared Blocked Gate for unrecoverable capability loss.
