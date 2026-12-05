---
name: ticket-management-orchestrator
description: Use when one or more confirmed requirements tickets are Ready for implementation, or when resuming In Progress or Blocked ticket delivery.
version: 1.0.0
license: MIT
---

# Ticket Management Orchestrator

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

If a ticket fails readiness, set it to `Blocked` only if orchestration had already started or the user explicitly wants it tracked as blocked. Otherwise leave it as `Draft`/`Ready` and report the readiness gap.

## Risk and Capability Preflight

At initial routing, choose **light** only for a single confirmed, `Ready`, standalone ticket whose change is local and reversible and does not alter shared interfaces, permissions, sensitive data, persistence/migrations, or deployment. Use **full** otherwise. On resume, recover the recorded path and recheck scope and risk; `In Progress` or a resolved `Blocked` status alone does not disqualify light. Use full if prior light eligibility cannot be established.

Before changing ticket state, establish authorized write access to the affected checkout and project artifacts, the ability to run required checks, and staffing for the selected path. Authors, fixers, and reviewers can be assigned to capable people or agents; do not assume delegation tools. Full needs an implementer distinct from the orchestrator and two distinct reviewers (contextual and fresh) at each gate, neither an author of the reviewed artifact. Record each reviewer's identity, role, verdict, and evidence. Self-review, an unstaffed role, or a missing verdict never counts as approval.

If light work reveals higher risk, stop, record the switch to full and repeat preflight. Preserve the in-flight diff. If production changes already exist, use an isolated pre-change revision for architecture and RED verification. Obtain both reviewers' approval at the architecture and test gates before reapplying or revising the preserved implementation, verifying GREEN, and proceeding to code and documentation review. If the baseline or staffing is unavailable after start, use the Blocked Gate.

Before changing ticket state, use [git-workspace-delivery](../git-workspace-delivery/SKILL.md) to verify versioned intake and any required merged planning PR, prepare the dedicated work branch, and record separate authorization for commits, push, and PR creation. Its checkpoint and publishing rules apply to both paths.

If a required capability is missing before start, report the gap and leave the ticket unchanged. If lost after start, use the Blocked Gate and record what evidence is missing. If write access itself is lost, report that `Blocked` could not be persisted and who must record it. Resume a blocked ticket only after the blocker is resolved and preflight passes again.

## Roles

### Orchestrator

Coordinates the run and owns ticket status. The orchestrator may edit tickets and run artifacts and make authorized milestone commits, but does not implement production code directly on the full path.

### Software Architect Agent

Must load `project-architecture-design`. Produces or updates living docs under `obsidian-vault/docs/<project>/`. Tickets may receive concise Architecture References and Implementation Handoff links, but architecture content must not be duplicated inside tickets.

### Reviewer A: Contextual

Receives requirements, current artifact/diff, previous issues, fix logs, and decisions. Preserves continuity and prevents regressions.

### Reviewer B: Fresh

Receives original requirements and current artifact/diff only. Keeps an unbiased first-principles view.

### Implementer / Fix Agent

Only non-reviewer agents apply requested changes. They fix only scoped issues and must not approve their own work.

### Test Author

Writes contract/integration/behavior/regression tests before production code, proves RED, and updates the Test Matrix.

### Documentation Author

Updates user-facing and technical docs or produces an explicit documentation waiver.

## Start and Light Path

After intake and preflight pass, create `.sdlc/orchestrations/<run-id>/` and record the path, capabilities, Git branches, intake revision, and authorizations in the run brief. Change `Ready` (or a resolved `Blocked`) to `In Progress`, updating both status fields. Keep run evidence local; keep ticket status, handoffs, living docs and durable decisions in tracked project artifacts.

On the **light path**, use a short brief and record targeted verification and the final review; do not create separate architecture, test, code, or docs review milestones. Make any affected docs changes with the ticket; link existing design guidance or a short handoff if needed. For behavior changes, observe and record the relevant test failing for the expected reason before production changes (RED), then passing after them (GREEN). For other changes, record the targeted check and why RED/GREEN does not apply.

Have one independent reviewer examine the final diff, acceptance criteria and test evidence. Record the identity, verdict and evidence. A rejection keeps the gate open: have a non-reviewer fix the issue, rerun affected checks and return the updated diff and evidence for review. Route suspect tests through the Test Correction Gate. Close only after approval and targeted verification.

Record the light implementation checkpoint after GREEN and independent approval; then proceed to closure.

## Full Path

Load `project-architecture-design`. Run architecture, test, code, and documentation gates with contextual reviewer A and fresh reviewer B at every stage, even when the architecture handoff is short or docs have a waiver. If either requests changes, a non-reviewer applies the scoped fix. Rerun affected checks and obtain both approvals on the corrected revision of every affected gate before advancing; previous approvals of changed artifacts or evidence are stale.

Record the start checkpoint after intake/preflight and each full milestone only after its gate passes. Apply the Git workspace skill's authorization and empty-checkpoint rules throughout.

### Milestone 1: Architecture Approved

1. Assign the architect; require `project-architecture-design`.
2. Create/update docs under `obsidian-vault/docs/<project>/`.
3. Run architecture reviewers A and B on the docs and proposed handoff. An unresolved implementation blocker keeps the handoff not ready; do not advance.
4. If either requests changes, use the architecture fix loop and re-review. If an implementation blocker prevents further work, record the not-ready handoff through the Blocked Gate.
5. Update tickets with Architecture References, Implementation Handoff, and architecture-ready checklist only after approval.
6. Record the architecture checkpoint.

### Milestone 2: Tests Approved / RED Verified

1. Assign the test author.
2. Write contract/integration/behavior tests.
3. Update Test Matrix.
4. Verify RED with command output evidence.
5. Run Test Reviewers A and B.
6. If either requests changes, spawn Test Fix Agent and re-review.
7. Record the tests checkpoint under the Git workspace skill's RED rules. Preserve approved RED evidence even when the branch must not contain a standalone failing commit.

### Milestone 3: Implementation Approved / GREEN Verified

1. Assign the implementer.
2. Implement only what is needed to pass approved tests.
3. Implementer must not modify approved tests. If a test is suspected wrong, enter Test Correction Gate.
4. Run targeted tests and relevant suite.
5. Run Code Reviewers A and B.
6. If either requests changes, spawn Code Fix Agent and re-review.
7. Record the GREEN implementation checkpoint.

### Milestone 4: Documentation Approved

1. Assign the documentation author.
2. Update user-facing docs, API docs, examples, changelog, migration notes, or produce a waiver.
3. Run Documentation Reviewers A and B.
4. If either requests changes, spawn Documentation Fix Agent and re-review.
5. Record the documentation checkpoint.

### Closure (Both Paths)

1. Use targeted checks for light; on full, run final integration verification (tests, lint, typecheck and build as available).
2. Complete the Final Verification Report (brief for light), including actual commands, verdicts, and any blockers.
3. Move completed tickets `In Progress` -> `Done` only after required evidence and approvals are current. If work cannot safely close, use the Blocked Gate.
4. At run closure, use `development-log-maintenance` to record durable changes or decisions in one concise `DEVELOPMENT-LOG.md` entry, not one per milestone. Skip read-only exploration that produces neither.
5. Record the closure checkpoint through `git-workspace-delivery`. Then hand off the verified branch to that skill for authorized push/PR creation or local-only delivery. Record Git delivery separately from `Done`; lack of publication permission alone does not block verified completion. Neither skill merges.

## Special Gates

### Test Correction Gate

Enter when an approved test or a test already used as RED evidence is suspected wrong. Stop affected implementation; do not bypass the gate by editing the test to make GREEN pass.

Rules:

- Implementer must not change the test.
- Orchestrator records the contradiction.
- Test Fix Agent evaluates and changes tests only if valid.
- Re-verify the corrected test's expected RED against the pre-change behavior before resuming implementation. On full, both test reviewers must re-approve with the new RED evidence.
- Rerun GREEN after implementation and redo all affected approvals, including the final review on light or both code approvals on full.

### Architecture Drift Gate

Enter when implementation reveals approved architecture is invalid.

Rules:

- Implementer does not improvise design.
- Architect Revision Agent updates docs through `project-architecture-design`.
- Architecture reviewers re-approve.
- Tickets/docs/tests are updated if needed.

### Blocked Gate

Enter after work has started when a phase cannot safely continue without a decision, dependency, required capability, or review/test evidence.

Actions:

1. Set affected ticket status to `Blocked`.
2. Synchronize frontmatter and body status.
3. Add blocker details to Implementation Handoff or Notes.
4. Record the missing capability or evidence and what would unblock work in the Review Ledger and Final Verification Report.
5. If this ends the run, log durable changes or decisions at closure as above. Record any durable blocker status through the Git workspace skill; do not publish blocked work as a verified delivery PR.

## Context Strategy

For each review phase:

- Reviewer A gets continuity context: previous issues, fix logs, decisions, current artifact.
- Reviewer B gets fresh context: original requirements, current artifact/diff and current gate evidence only.

Keep prior verdicts, fixes and review reasoning out of Reviewer B's context.

## Output Artifacts

Store local run evidence in `.sdlc/orchestrations/<run-id>/`. Use the brief, review ledger, and final verification report on both paths (short records on light); add `test-matrix.md`, `implementation-report.md`, and `documentation-report.md` on full.

## Supporting Files

- `templates/orchestration-brief.md`
- `templates/review-ledger.md`
- `templates/test-matrix.md`
- `templates/final-verification-report.md`
- `references/reviewer-prompts.md`
- `references/fix-agent-prompts.md`
- `references/tickets-system-integration.md`
- `references/worked-example.md`
- `references/decisions.md`
- `references/skill-verification-checklist.md`

## Common Pitfalls

1. Treating `Blocked` as a free-form note instead of canonical status.
2. Updating frontmatter status but forgetting the body status line.
3. Duplicating architecture docs inside tickets instead of linking `obsidian-vault/docs/<project>/`.
4. Letting Reviewer B see prior review history and lose fresh perspective.
5. Implementing production behavior before observing RED, or before both test approvals on full.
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
- [ ] Behavior changes have RED before production code and GREEN afterward, and applicable approvals were renewed after corrections.
- [ ] Checkpoints and publication matched their separate Git authorizations; ticket completion and PR status are distinct; nothing was merged.
- [ ] Tickets ended as `Done` or `Blocked` with evidence.
- [ ] Durable changes or decisions, if any, were recorded once at run closure.
