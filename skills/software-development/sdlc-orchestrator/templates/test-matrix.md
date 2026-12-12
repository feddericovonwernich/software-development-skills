# Test Matrix

This is a worker outcome. Use the `fields.json` schema in [Agent Outcome](agent-outcome.md#fieldsjson): `writer`, `status` (`COMPLETE` or `BLOCKED`) and an `evidence` list. The CLI-generated frontmatter adds registered dispatch identity plus `factoryBuild` and `factorySourceRevision`; do not put legacy build labels in the body. Every `COMPLETE` producer must cite retained evidence. For planning only, capture the plan itself and cite its path and digest in `evidence`. If evidence or inputs are missing use `status: BLOCKED` and name the blocker and needed decision in the body.

Publish the exact assigned original with `artifact publish` and reply with its path and status as described in [Agent Outcome](agent-outcome.md). The receiving orchestrator validates it and independently checks writer, allowed changes, completeness and evidence before accepting its exact digest; the author must not self-accept. For raw output, use `evidence capture`; retain its `path`, `sha256`, `factoryBuild`, and `factorySourceRevision` in each frontmatter evidence entry. Preserve approved baseline records; subsequent GREEN evidence belongs in the implementation outcome. For a staged plan-only submission, use the staged plan section instead of the test table and execution evidence below; record the plan binding and mark execution not run.

For a staged test outcome: `<slice ID; exact pre-slice production commit or immutable binding; prerequisite exercised; approved plan binding>`.

## Test coverage

| Requirement ID | Ticket ID | Acceptance Criterion / Scenario | Test File | Test Name | Type | Baseline Evidence |
|---|---|---|---|---|---|---|
| `REQ-001` | `<ticket>` | `<scenario>` | `tests/...` | `<test>` | `<type>` | `<classification, retained output path + hash>` |

## Execution evidence

Identify the retained test diff separately from logs. Supply the exact pre-change production revision and setup and baseline references for the [review binding](../../../../docs/factory-closure.md), including on the initial whole-ticket run.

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

For a staged Full **Not Applicable** decision, retain revision-bound successful setup output (commands, loaded revision, build/configuration and applicable prerequisites) and observations showing the executable boundary is absent and no legitimate broader entrypoint can reach the assertion. Bind the exact scoped test contract and the candidate build/setup, invocation, isolation and evidence plan. Mark predecessor setup **passed** and behavior **not run**; do not put candidate GREEN here.

## Staged plan (plan-only review; omit from slice outcomes)

Identify the initial baseline and how each later baseline will be bound to approved GREEN. Map all acceptance and safeguard criteria, not only the first implementable slice. Identify cumulative integration checks, replay evidence, and enablement gates. Record expected results, not executed RED, in this plan-only review.

| Slice | Criterion or required check | Purpose | Earliest milestone blocked and why | Boundary and prerequisite | Smallest proving observation | Expected baseline result |
|---|---|---|---|---|---|---|
| `<slice ID or cumulative>` | `<criterion IDs and check>` | `<functional proof, operational verification, or harness preflight>` | `<controlled proof, enablement or closure; concrete dependency or risk>` | `<entry point and required prior behavior>` | `<observable pass condition and evidence>` | `<expected RED, passing prerequisite/supplemental check, proposed Not Applicable for a genuinely new executable boundary, or final delivery binding for cumulative-only verification>` |

## Test Integrity Guard

- Approved tests must not be modified by production implementers.
- Suspect tests go through the Test Correction Gate. Write new RED/GREEN evidence as applicable and obtain new approvals for affected gates; do not rewrite earlier outcomes.
