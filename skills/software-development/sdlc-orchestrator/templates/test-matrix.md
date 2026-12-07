# Test Matrix

Write the RED outcome at the path assigned in the dispatch and feedback separately under the [dispatch contract](agent-dispatch.md#write-scope-and-checks). Preserve approved RED records; subsequent GREEN evidence belongs in the implementation outcome. For a staged plan-only submission, use the staged plan section instead of the test table and RED Evidence section below; record the plan binding and identify RED evidence as not applicable to plan review.

Assignment: `<gate>-<round>-<role>[-<seat>]`

Author: `<assigned test author identity and role>`

Status: `COMPLETE | BLOCKED`

For a staged RED outcome: `<slice ID; exact pre-slice production commit or immutable binding; prerequisite exercised; approved plan binding>`.

Artifact: `<exact test commit SHA and scope, or scoped test snapshot/diff paths and digests; if unavailable, none + reason>`

Evidence: `<captured RED output paths and hashes, or none + reason>`

For staged RED, bind the output to a captured run-input record identifying the production and test artifacts actually loaded, including any build or runtime entry point used. Give both reviewers the same record, without prior verdict or ledger links.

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

## Staged plan (plan-only review; omit from RED outcomes)

Identify the initial baseline and how each later baseline will be bound to approved GREEN. Map all acceptance and safeguard criteria, not only the first implementable slice. Name cumulative integration checks, replay evidence, and any enablement gates. Record no RED result for this review.

| Slice | Acceptance or safeguard criteria | Observable boundary and prerequisite | Expected behavioral failure | Required cumulative or replay evidence |
|---|---|---|---|---|
| `<slice ID>` | `<criterion IDs>` | `<entry point and prior approved behavior>` | `<assertion that fails after the prerequisite succeeds>` | `<check and evidence>` |

## Test Integrity Guard

- Approved tests must not be modified by production implementers.
- Suspect tests go through the Test Correction Gate. Write new RED/GREEN evidence as applicable and obtain new approvals for affected gates; do not rewrite earlier outcomes.
