# Test Matrix

Write the test outcome at the path assigned in the dispatch and feedback separately under the [dispatch contract](agent-dispatch.md#write-scope-and-checks). Preserve approved baseline records; subsequent GREEN evidence belongs in the implementation outcome. For a staged plan-only submission, use the staged plan section instead of the test table and execution evidence below; record the plan binding and mark execution not run.

Assignment: `<gate>-<round>-<role>[-<seat>]`

Author: `<assigned test author identity and role>`

Status: `COMPLETE | BLOCKED`

For a staged test outcome: `<slice ID; exact pre-slice production commit or immutable binding; prerequisite exercised; approved plan binding>`.

Artifact: `<exact test commit SHA and scope, or scoped test snapshot/diff paths and digests; if unavailable, none + reason>`

Evidence: `<retained baseline output paths and hashes, or none + reason>`. Give both reviewers the same bound technical inputs and evidence without prior verdict or ledger links.

Blockers: `<unresolved condition and required decision/input, or none>`

| Requirement ID | Ticket ID | Acceptance Criterion / Scenario | Test File | Test Name | Type | Baseline Evidence |
|---|---|---|---|---|---|---|
| `REQ-001` | `<ticket>` | `<scenario>` | `tests/...` | `<test>` | `<type>` | `<classification, retained output path + hash>` |

## Execution evidence

Loaded inputs: `<observed production and test identities, built entry point and relevant runtime/dependencies or fixtures; none + reason if not run>`.

Setup result: `<passed | setup failed | not run; actual boundary/observation and retained preflight reference if reused>`.

Behavior result: `<behavioral RED | behavior passed | not run; report unexpected failures as observed, not as RED>`. For a passing predecessor check, identify it as prerequisite or supplemental evidence.

Command:

```bash
<command>
```

Expected assertion and result:

```text
<what must be observed once the prerequisite succeeds>
```

Actual output excerpt:

```text
<output>
```

## Staged plan (plan-only review; omit from executed outcomes)

Identify the initial baseline and how each later baseline will be bound to approved GREEN. Map all acceptance and safeguard criteria, not only the first implementable slice. Identify cumulative integration checks, replay evidence, and enablement gates. Record expected results, not executed RED, in this plan-only review.

| Slice | Criterion or required check | Purpose | Earliest milestone blocked and why | Boundary and prerequisite | Smallest proving observation | Expected baseline result |
|---|---|---|---|---|---|---|
| `<slice ID or cumulative>` | `<criterion IDs and check>` | `<functional proof, operational verification, or harness preflight>` | `<controlled proof, enablement or closure; concrete dependency or risk>` | `<entry point and required prior behavior>` | `<observable pass condition and evidence>` | `<expected RED for new/changed behavior, or passing prerequisite/supplemental check; not applicable for cumulative-only verification on the final delivery binding>` |

## Test Integrity Guard

- Approved tests must not be modified by production implementers.
- Suspect tests go through the Test Correction Gate. Write new RED/GREEN evidence as applicable and obtain new approvals for affected gates; do not rewrite earlier outcomes.
