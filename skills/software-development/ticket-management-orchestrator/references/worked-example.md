# Worked Examples

## Light: Local empty-state text

A single `Ready`, standalone ticket changes empty-state copy on one screen. The source intake contains matching user confirmation. The change is reversible with no shared interface, permission, sensitive-data, persistence, or deployment impact. Write/test capability and an independent reviewer are available; commits are not authorized.

1. Record the light-path rationale and preflight in the brief under `.sdlc/orchestrations/<run-id>/`; move the ticket to `In Progress`.
2. Verify the old copy fails the targeted behavior test (RED), then update the copy and verify GREEN.
3. Obtain independent approval of the final diff and test evidence, record the verdict, and close to `Done`. There are no separate stage gates and no commits. Record the shipped change in one concise log entry.

## Full: Resumable onboarding checkpoint API

`ONB-T-448-add-resumable-onboarding-checkpoint-api.md` changes a shared interface and persistence. Validate ticket readiness and linked confirmed intake. With write/test access and the full path staffed, including contextual and fresh reviewers, start the run. If explicitly authorized, commit the start and subsequent approved milestones.

1. The architect designs the checkpoint contract in living docs under `obsidian-vault/docs/onboarding/`. Both reviewers approve the design and proposed handoff before approved links are added to the ticket.
2. The test author verifies RED for save, restore and stale-write conflict; both reviewers approve tests and evidence.
3. The implementer verifies GREEN without editing approved tests. Both code reviewers approve. If a test is wrong, a test fixer corrects it through the correction gate and both affected test and code reviews are repeated.
4. Both documentation reviewers approve the API docs. Final integration verification passes, both status fields move to `Done`, and the orchestrator records the durable compatibility decision once at closure.

If an unresolved retention policy blocks implementation, the handoff is not ready. Set the started ticket to `Blocked` in both fields; record the missing decision in the handoff, ledger and final report. Without an independent reviewer before start, leave it `Ready` and report the missing capability.
