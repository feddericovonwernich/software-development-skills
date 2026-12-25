# Review Verdict

Independently examine the assigned requirements, exact artifact and technical evidence. Decide whether each criterion holds and explain why. Do not edit reviewed artifacts, evidence, round records, other outcomes or feedback. Light uses one independent reviewer per round.

Use `factory_assignment_context` to inspect the assignment and `factory_submit_verdict` to record your decision, including when blocked. Pass literal Markdown in `body`, not a shell command. Use `factory_capture_evidence` where available for observations that must survive teardown. Only in runtimes without native submission tools, supply a findings file:

```sh
factory --root "$WORKTREE" artifact verdict "$DISPATCH" --verdict "$VERDICT" --body body.md --evidence-ref "$RETAINED_PATH"
```

In a [checked round](../../../../docs/ticket/reviews.md#checked-rounds) give each problem as an entry of `findings` as the dispatch describes, and keep the body for what you checked and could not check: the checker rules on the entries.

Choose explicitly; there is no default:

- `APPROVED`: the exact dispatched decision and binding are supported.
- `REQUEST_CHANGES`: review is complete but corrections are required. This is not approval.
- `BLOCKED`: inputs prevent a merits decision. Identify the missing evidence, access or decision in Blockers.

Read each assigned source with `factory_review_source` using its ID from `factory_assignment_context`. For approval cite `current_evidence` IDs in `evidence_refs` (CLI: `--evidence-ref PATH` from `bound_evidence`); a new capture is not part of the reviewed binding. For changes or blockers you can also attach raw observations where allowed. If blocked without evidence, omit it. Only for architecture or tests/plan with no applicable technical evidence, substitute `evidence_not_applicable` with a specific reason; explain why and cite retained requirements and design or plan.

The CLI derives the immutable destination, identity, status, approval fields and session provenance. Never transcribe paths, hashes or identity into publication fields or body. Reply with the returned path and status only.

The receiving orchestrator reads all of `handoff read ROUND_FILE ASSIGNMENT ATTEMPT --text`, including verdict/status, decision, binding and evidence. After independently examining the actual writer, allowed changes and completeness, only the orchestrator runs `handoff accept ROUND_FILE ASSIGNMENT ATTEMPT --writer OBSERVED_WRITER --validation FILE` with the validation file it names. Acceptance is not approval. No author, reviewer or worker may accept their own handoff.

## Verdict body

Decision: `<criteria reviewed and reasoning for your verdict>`

Artifact and evidence: `<scope examined, observations, limitations and gaps; refer to dispatched inputs by name>`

Blockers: `<what prevents review from completing, or none>`

## Findings

- `<finding ID>` — `<critical | important | minor | question>`: `<observation and concrete location or evidence>`.

## Required fixes

For a proposed blocker, name the exact criterion, demo step, gate or safeguard, the concrete harm or false result within the approved exposure, and the earliest milestone it would block. Surface unresolved scope rather than narrowing a commitment. Record safe out-of-scope concerns as nonblocking findings.

- `<finding ID; criterion, gate, or safeguard; what cannot advance; required correction and observable result that resolves it, or none>`.

Ticket status recommendation: `<keep In Progress | mark Blocked | ready for next gate or closure>`.
