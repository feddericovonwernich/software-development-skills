# Test Matrix

Write this RED outcome at the path assigned in the dispatch and your separate feedback file under the [dispatch contract](agent-dispatch.md#write-scope-and-checks). Preserve approved RED records; subsequent GREEN evidence belongs in the implementation outcome.

Assignment: `<gate>-<round>-<role>[-<seat>]`

Author: `<assigned test author identity and role>`

Status: `COMPLETE | BLOCKED`

Artifact: `<exact test commit SHA and scope, or scoped test snapshot/diff paths and digests; if unavailable, none + reason>`

Evidence: `<captured RED output paths and hashes, or none + reason>`

Blockers: `<unresolved condition and required decision/input, or none>`

| Requirement ID | Ticket ID | Acceptance Criterion / Scenario | Test File | Test Name | Type | RED Evidence |
|---|---|---|---|---|---|---|
| `REQ-001` | `<ticket>` | `<scenario>` | `tests/...` | `test_...` | `contract/integration/behavior/regression` | `<captured output path + hash>` |

## RED Evidence

Command:

```bash
<command>
```

Expected failure:

```text
<why this must fail before implementation>
```

Actual output excerpt:

```text
<output>
```

## Test Integrity Guard

- Approved tests must not be modified by production implementers.
- Suspect tests go through the Test Correction Gate. Write new RED/GREEN evidence as applicable and obtain new approvals for affected gates; do not rewrite earlier outcomes.
