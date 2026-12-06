# Agent Dispatch

Save under the run root as `dispatch/<gate>-<round>-<role>[-<seat>].md`. Use a seat suffix for parallel assignments of the same role. All run paths below are relative to the run root; label repository paths with their repository.

Assignment: `<gate>-<round>-<role>[-<seat>]`

Gate / Round / Role: `<gate> / <round> / <role>`

Assigned to: `<worker or independent reviewer identity>`

Ticket and acceptance criteria: `<ticket path + version; criterion IDs and required behavior>`

Objective: `<work or review decision required>`

## Inputs and versions

- `<allowed path + exact revision or digest; why needed>`

For a fresh reviewer, include only current requirements, scoped artifact and current technical evidence. Explicitly allowlist any clean packet files reached through links. Check links and attachments transitively; exclude the ledger, earlier verdicts, fix narratives, and any route to them. A contextual reviewer may receive prior findings and fixes as original files.

## Write scope and checks

Editable work paths: `<specific paths, or none; always none for reviewers>`

Evidence output paths, if authorized: `<scoped snapshot/diff and check-output paths, or none>`

Required checks: `<commands or review checks and expected evidence>`

Outcome: `outcomes/<same assignment key>.md`

Outcome template: `<choose the applicable template below>`

Stop conditions: `<completion criteria, missing inputs, failed checks or boundary conflicts; record blockers in the assigned outcome>`

## Choosing an outcome template

- Architect: prepend the [common outcome header](agent-outcome.md#common-header) to the proposed handoff using the [existing architecture references template](../../project-architecture-design/references/templates/ticket-architecture-references.template.md). Bind the proposal and living docs to exact content; record implementation blockers, not an approved handoff.
- Test author: [RED test matrix](test-matrix.md).
- Implementer, fixer or documentation author: [agent outcome](agent-outcome.md).
- Reviewer: [review verdict](review-verdict.md).

After writing the outcome, reply in chat with only its run-relative path and status. If it cannot be written, the handoff fails; chat does not substitute for the file.
