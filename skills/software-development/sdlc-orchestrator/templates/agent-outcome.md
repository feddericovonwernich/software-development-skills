# Agent Outcome

Write `outcome.md` to the exact attempt path in the dispatch, and write your separate assigned feedback file under the [dispatch contract](agent-dispatch.md#write-scope-and-checks). Use the common header and only the applicable role section. Do not overwrite earlier outcomes.

## Common header

Run / Ticket / Gate / Scope / Round / Assignment / Attempt: `<copy the recorded dispatch values>`

Author: `<assigned writer identity and role>`

Status: `COMPLETE | BLOCKED`

Artifact: `<exact commit SHA and scope, or scoped snapshot/diff paths and digests; if blocked without an artifact, none + reason>`

Evidence: `<immutable paths and hashes, or none + reason>`

Blockers: `<unresolved condition and decision/input needed, or none>`

## Implementer

- Scoped implementation diff: `<path and digest>`.
- Actual GREEN/check results: `<command, result and captured output path + hash for each; for light behavior changes include targeted RED evidence too>`.

## Fixer

- Original findings addressed: `<verdict path and finding IDs → correction; unresolved items → Blockers>`.
- Corrected artifact and reruns: `<scoped diff or snapshot path + digest; commands, results, output paths + hashes>`.
- Test fix only: for a rejected staged plan-only round include the corrected plan and exact binding, with RED marked not applicable. Otherwise include the corrected per-round acceptance mapping and actual RED result. Use the [test matrix](test-matrix.md) and preserve the earlier plan or matrix unchanged.

Keep finding and fix references here, not in the corrected artifacts or technical evidence supplied to fresh review.

## Documentation author

- Implementation revision: `<exact commit or scoped snapshot/diff + digest>`.
- Documentation: `<scoped docs diff path + digest, or reasoned waiver tied to that revision>`.
- Checks: `<commands, results, output paths + hashes, or none + reason>`.
