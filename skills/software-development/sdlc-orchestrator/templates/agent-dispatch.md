# Agent Dispatch

Write `dispatch.md` at the exact role/seat attempt path chosen by the orchestrator. Use the same assignment key and attempt in the dispatch and original outcome. Label absolute input and output paths with their repository where applicable.

Run / Ticket: `<run ID> / <canonical ticket ID>`

Factory Build: `<dispatch author's build from SOFTWARE_FACTORY_BUILD, or unknown>`
Factory Source Revision: `<dispatch author's SOFTWARE_FACTORY_SOURCE_REVISION, or unknown>`

Output producer: record your own `SOFTWARE_FACTORY_BUILD` and `SOFTWARE_FACTORY_SOURCE_REVISION`, using `unknown` for either unavailable value, not the dispatch's provenance. For retained raw evidence, record its relative path, SHA-256, and capturing build and source revision in the output's evidence list; do not edit raw bytes. Preserve original provenance on reuse.

Assignment: `<gate>-<round>-<role>[-<seat>]`

Gate / Scope / Round / Role / Attempt: `<canonical gate> / <scope> / <round> / <role or seat> / <attempt>`

Assigned to: `<worker or independent reviewer identity>`

Ticket and acceptance criteria: `<ticket path + version; criterion IDs and required behavior>`

Objective: `<work required; for review, the one decision this gate and scope must make>`

Expected observation: `<result or technical evidence that resolves the work or review decision>`

Purpose: `<functional proof, operational verification, or harness preflight; for a plan or cumulative review, label its checks>`

Milestone this decision or check blocks and why: `<earliest existing milestone and concrete dependency or risk>`

Application lifecycle: `<recorded stage, core outcome, agreed operating boundaries and application lifecycle policy reference>`


## Inputs and versions

- `<allowed path + exact revision or digest; why needed>`

For a fresh reviewer, include only current requirements, scoped artifact, current technical evidence, and the shared lifecycle policy with the current stage, core outcome and operating boundaries. For scope and ownership review, explicitly allowlist version-bound relevant sibling acceptance criteria and ownership as current requirements and relevant existing implementation evidence; if no siblings apply, record that determination. Use clean excerpts bound to their sources when complete files or links expose review history. Supply clean, version-bound lifecycle context without links to review history. Explicitly allowlist any clean packet files reached through links. Check links and attachments transitively; exclude orchestration indexes, earlier verdicts, fix narratives, and any route to them. A contextual reviewer may receive prior findings and fixes as original files.

## Write scope and checks

Editable work paths: `<specific paths, or none; always none for reviewers>`

Evidence output paths, if authorized: `<scoped snapshot/diff and check-output paths, or none>`

Permitted effects: `<explicitly authorized effects and bounds, or none; a review decision grants no execution authority>`

Required checks: `<commands or review checks and expected evidence>`

Outcome: `<exact absolute attempt path to outcome.md or verdict.md>`

Outcome template: `<choose the applicable template below>`

Feedback assignment ID: `<ticket ID>-<assignment key>-<attempt>` (unique in the run).

Feedback: `<exact absolute feedback root>/<feedback assignment ID>.md` (your single-writer file). The factory supplies its shared planning-checkout feedback root to child orchestrators; standalone orchestration uses its own run-root `feedback/` directory. This path may be outside the worker's checkout.

Create the feedback file only to report concrete friction. Use `<assignment-id>:<sequence>` and record your identity/role, ticket and run, observation, impact, affected instruction or tool, and optional suggestion. Do not record secrets or write another participant's feedback. Reviewers must not access other feedback; this is an output-only path, not review evidence.

Stop conditions: `<completion criteria, missing inputs, failed checks or boundary conflicts; record blockers in the assigned outcome>`

## Choosing an outcome template

- Architect: prepend the [common outcome header](agent-outcome.md#common-header) to the proposed handoff using the [existing architecture references template](../../project-architecture-design/references/templates/ticket-architecture-references.template.md). Bind the proposal and living docs to exact content; record implementation blockers, not an approved handoff.
- Test author: [test matrix](test-matrix.md).
- Implementer, fixer or documentation author: [agent outcome](agent-outcome.md).
- Reviewer: [review verdict](review-verdict.md).

After writing the outcome, reply in chat with only its run-relative path and status. If it cannot be written, the handoff fails; chat does not substitute for the file.
