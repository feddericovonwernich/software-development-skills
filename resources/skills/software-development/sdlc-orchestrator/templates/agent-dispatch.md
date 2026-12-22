# Agent Dispatch

Prepare this body, then use the factory CLI to generate the immutable dispatch and register its exact digest in the round:

```sh
factory --root "$WORKTREE" dispatch prepare "$ROUND_FILE" ROLE \
  --prerequisite "$PREREQUISITE" --assignment "$ASSIGNMENT" --attempt N --body "$BODY_FILE"
```

The command derives frontmatter identity (`record`, `run`, `ticket`, `gate`, `scope`, `round`, `decision`, `binding`, `mode`, `role`, `writer`, `assignment`, `attempt`, `outcome`) from the round and its assignment arguments. The factory names the session (`writer`); never choose one. It adds `factoryBuild` and `factorySourceRevision` from the dispatch author's session. Do not hand-write or copy these fields or legacy build-label prose. Use the returned dispatch path and digest; inspect with `factory --root "$WORKTREE" dispatch inspect "$DISPATCH"` before launch.

Workers use `factory_assignment_context` and submit their own [outcome](agent-outcome.md) or [verdict](review-verdict.md) through the assigned native tool or dispatch-bound CLI. Give workers authorized source and scratch paths, not permission to edit original handoffs. The factory derives capture records and publishes the receipt.

For managed work, use only the assigned session and generation. If authority is stale, stop and report it; never recreate launch credentials or publish from another session. Finish the turn cleanly after submission. Native lifecycle handles activation and release.

## Assignment body

For a checkpoint, `dispatch prepare` writes the assignment itself: it puts `## Assigned unit` (unit, kind, write scope, verification, `integration`, later units) first, then `## Context only (not this assignment)` with the parent acceptance, then this body under `## Coordinator notes`. It returns the same unit as `assignment`. Write this body for that unit. Do not restate a parent or integration goal as the objective, and do not widen its write scope.

To verify the candidate an earlier slice left, add `--verify-retained --check FILE` ([verifying a retained candidate](../../../../docs/ticket/objectives.md#verifying-a-retained-candidate)). The CLI then writes `## Assigned unit` as a `verify` unit that writes nothing, with the verify duty instead of the implementation duty. Do not ask the worker to edit or to "confirm" in prose: if the objective refuses the verification, prepare an ordinary implementation dispatch instead. Before preparing, `objective inspect` shows whether the objective may verify it (`verifyRetained`) and what must come first (`requires`: a recorded strategy, or the owner's reset decision).

Ticket and acceptance criteria: `<ticket path + version; criterion IDs and required behavior>`

Objective: `<work required; for review, the one decision this gate and scope must make>`

Expected observation: `<result or technical evidence that resolves the work or review decision>`

Purpose: `<functional proof, operational verification, or harness preflight; for a plan or cumulative review, label its checks>`

Milestone this decision or check blocks and why: `<earliest existing milestone and concrete dependency or risk>`

Application lifecycle: `<recorded stage, core outcome, agreed operating boundaries and application lifecycle policy reference>`

## Inputs and versions

Full tests (including plan and fixes): verify generated `approved_inputs` against architecture and any required plan and preceding GREEN decisions before work.

Separate documentation authors and fixers: check `approved_inputs` against the whole-ticket or cumulative code approval, revision and outcomes before work.

Full implementation: use a non-owner author or fixer. Check generated `approved_tests` against the whole or slice decision, matrix binding and both accepted verdict originals before editing. Stop on drift.

- `<allowed path + exact revision or digest; why needed>`

For a fresh reviewer, include only current requirements, scoped artifact, current technical evidence, and the shared lifecycle policy with the current stage, core outcome and operating boundaries. For scope and ownership review, explicitly allowlist version-bound relevant sibling acceptance criteria and ownership as current requirements and relevant existing implementation evidence; if no siblings apply, record that determination. Use clean excerpts bound to their sources when complete files or links expose review history. Supply clean, version-bound lifecycle context without links to review history. Explicitly allowlist any clean packet files reached through links. Check links and attachments transitively; exclude orchestration indexes, earlier verdicts, findings, old dispatches, and feedback. Fresh reviewers receive identical inputs and technical evidence; omit prior verdicts and history.

## Write scope and checks

Editable work paths: `<specific paths, or none; always none for reviewers>`

Evidence output paths, if authorized: `<scoped snapshot/diff and check-output paths, or none>`

Permitted effects: `<explicitly authorized effects and bounds, or none; a review decision grants no execution authority>`

Required checks: `<commands or review checks and expected evidence>`

Outcome: `<assigned outcome.md for non-reviewers; reviewer destination comes from the generated command>`

Outcome template: `<agent-outcome.md, test-matrix.md, or review-verdict.md>`

Feedback assignment ID: `<ticket ID>-<assignment key>-<attempt>` (unique in the run).

Feedback: `<exact absolute feedback root>/<feedback assignment ID>.md` (your single-writer file). The factory supplies its shared planning-checkout feedback root to child orchestrators; standalone orchestration uses its own run-root `feedback/` directory. This path may be outside the worker's checkout.

Create the feedback file only to report concrete friction. Use `<assignment-id>:<sequence>` and record your identity/role, ticket and run, observation, impact, affected instruction or tool, and optional suggestion. Do not record secrets or write another participant's feedback. Reviewers must not access other feedback; this is an output-only path, not review evidence.

Stop conditions: `<completion criteria, missing inputs, failed checks or boundary conflicts; record blockers in the assigned outcome>`

## Choosing an outcome template

- Architect: prepend the [common outcome body](agent-outcome.md#outcome-body) to the proposed handoff using the [existing architecture references template](../../project-architecture-design/references/templates/ticket-architecture-references.template.md). Bind the proposal and living docs to exact content; record implementation blockers, not an approved handoff.
- Test author: [test matrix](test-matrix.md).
- Implementer, fixer or documentation author: [agent outcome](agent-outcome.md).
- Reviewer: [review verdict](review-verdict.md). Independently assess criteria and evidence and choose a verdict explicitly. Never preselect approval, copy identity, paths or hashes, or write a helper script.

Publish the assigned original and reply in chat with only its run-relative path and status. The receiving orchestrator validates it and independently checks attribution, allowed writes, completeness and evidence before accepting its exact original digest; authors and reviewers must not self-accept. If the outcome cannot be written, the handoff fails; chat does not substitute for the file.
