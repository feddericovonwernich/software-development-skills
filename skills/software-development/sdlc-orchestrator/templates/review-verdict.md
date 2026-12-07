# Review Verdict

Write your assigned verdict file, `outcomes/<same assignment key>.md`, and your own separate feedback file under the [dispatch contract](agent-dispatch.md#write-scope-and-checks). Do not edit the reviewed artifact, evidence, ledger, or other outcomes or feedback. Light uses this same template with one independent reviewer per round.

Assignment: `<gate>-<round>-<role>[-<seat>]`

Author: `<independent reviewer identity and role>`

Status: `COMPLETE | BLOCKED`

Artifact: `<exact reviewed commit SHA and scope, or reviewed snapshot/diff paths and digests; if unavailable, none + reason>`

Evidence: `<reviewed technical evidence paths and hashes, or none + reason>`

Blockers: `<what prevents review from completing, or none>`

Verdict: `APPROVED | REQUEST_CHANGES | BLOCKED`

Approved content: `<exact artifact and evidence bindings above, only for APPROVED; otherwise none>`

`COMPLETE` with `REQUEST_CHANGES` records a completed review, not approval. Use `BLOCKED` for both fields if missing or insufficient inputs prevent a verdict on the merits.

## Findings

- `<finding ID>` — `<critical | important | minor | question>`: `<observation and concrete location or evidence>`.

## Required fixes

Tie required fixes to a confirmed criterion, required gate, or concrete safeguard. Record safe out-of-scope concerns as nonblocking findings.

- `<finding IDs and required changes/checks, or none>`.

Ticket status recommendation: `<keep In Progress | mark Blocked | ready for next gate or closure>`
