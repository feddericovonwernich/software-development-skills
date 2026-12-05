# Test Matrix

Run ID: `<run id>`
Project: `<project>`

| Requirement ID | Ticket ID | Acceptance Criterion / Scenario | Test File | Test Name | Type | RED Evidence | GREEN Evidence | Approval |
|---|---|---|---|---|---|---|---|---|
| `REQ-001` | `<ticket>` | `<scenario>` | `tests/...` | `test_...` | `contract/integration/behavior/regression` | `<command + expected failure>` | `<command + pass>` | `A/B` |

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
- Suspect tests go through the Test Correction Gate. Replace stale RED/GREEN evidence and obtain new approvals for affected gates.
