# Final Verification Report

**Factory-owned blockage:** Before returning `BLOCKED` after taking ownership, even if preflight fails before ticket start, publish both the mandatory report and ticket outcome with `factory --root WORKTREE assignment block-ticket RECORD --attempt N --body FILE [--evidence FILE]`. Use the assigned attempt and describe the blocker, last verified behavior, missing checks and concrete next action below. Supply a JSON array of captured evidence records (default `[]`). Do not publish a separate report or claim a handoff if publication fails.

## Completion

For completion, `closure prepare RECORD --body body.md --passed CHECK EVIDENCE_PATH ...` publishes this report: it derives `writer`, `status: COMPLETE`, `closure_sha256`, `revision` and `checks`, and links the next immutable revision from the brief ([factory closure](../../../../docs/factory-closure.md#closure-json-and-retained-report)). Write only the body below; do not publish the report again with `artifact publish`, and do not edit a published report.

## Standalone blockage

A standalone run (no factory ticket ownership) publishes its blocker with `factory --root "$WORKTREE" artifact publish "$RECORD" final-verification-report.md --fields fields.json --body body.md`, setting `status` to `BLOCKED` and omitting completion-only fields. Renewals use `final-verification-report-02.md`, `-03.md`, etc.; the publisher links each digest in the brief. `fields.json` must identify the pinned ticket-run owner; `artifact publish` adds the verified `run`, `ticket`, `writer`, `factoryBuild` and `factorySourceRevision` YAML frontmatter. Do not add producer values as prose. For raw evidence retained by the report, include the capture result in its `evidence` list:

```json
{
  "writer": "<owner from ticket-run.md>",
  "status": "BLOCKED",
  "evidence": [
    {
      "path": "<delivery-root-relative retained path>",
      "sha256": "<64 lowercase hex characters>",
      "factoryBuild": "<capturing build or unknown>",
      "factorySourceRevision": "<capturing commit or unknown>"
    }
  ]
}
```

Use `"evidence": []` if the report contains no raw evidence; explain gaps in the body. The published frontmatter is the machine-readable record; this body is its human-readable verification report.

Run ID: `<run id>`
Project: `<project>`
Path: `<active brief route, checklist/review mode, staged, documentation and replay requirements>`
Renewals: `<recorded drift/correction decisions and superseded path/binding pairs, or none>`
Separate documentation: `<reviewed commit or snapshot and checkout comparison, if required>`
Ticket brief: `<link>`
Review evidence: `<round links and accepted original outcome/verdict paths with expected SHA-256 and exact artifact/evidence bindings>`
Durable closure decision: `<log entry reference, or none>`
Final verdict: `APPROVED | BLOCKED | CANCELLED`
Git handoff: `<repository/branch and verified revision; local-only, pushed, or PR URL>`
Planning repository handoff, if separate: `<ticket branch/revision, shared-base status, companion PR if applicable>`

## Ticket Status Updates

| Ticket ID | File | Initial Status | Final Status | Evidence |
|---|---|---|---|---|
| `<ticket>` | `<path>` | `Ready` | `Done/Blocked` | `<original outcome and verdict paths>` |

## Requirement Coverage

| Requirement ID | Ticket ID | Covered? | Evidence |
|---|---|---|---|
| `REQ-001` | `<ticket>` | `yes/no` | `<test/doc/code>` |

For staged full delivery, list the slice ID for each criterion, link the approved whole-ticket plan, accepted per-slice baseline decisions and evidence (valid RED, a passing prerequisite or supplemental check, or an approved Not Applicable decision), and delivered verification bindings. Identify any uncovered criteria. Link the final cumulative integration and required replay evidence against the exact delivered revision; slice approvals do not establish final coverage on their own.

## Demo evidence

For the ticket that owns replay: link the confirmed contract, exact tested revision or artifact binding, approved target and exposure, authorization, no-effect readiness and correlated attempt record. Report offline proof separately. For replay, record the expected observations, observed result (`not started`, `success`, `failure`, or `unknown`), and independent evidence paths and digests retained before teardown. Link any unresolved effect or authorized safe disposition; neither is successful replay. Required replay must pass the existing review gate before `Done`. For a prerequisite, identify the increment it unblocks without claiming demo evidence.

## Milestone Commits

Record authorized commits made for this run; note checkpoints kept as evidence only, including RED when published history must stay green.

| Milestone | Commit SHA | Message |
|---|---|---|
| Start | `<sha>` | `<message>` |
| Architecture | `<sha>` | `<message>` |
| Tests | `<sha>` | `<message>` |
| Implementation | `<sha>` | `<message>` |
| Separate documentation decision (if required) | `<sha>` | `<message>` |
| Closure | `<sha>` | `<message>` |

## Commands Run

| Command | Result | Notes |
|---|---|---|
| `<command>` | `pass/fail/skipped` | `<accepted output path + hash, or reason skipped>` |

## Documentation

Updated docs:
- `<path>`

Waiver, if any:
- `<reason>`

## Blockers

| Ticket | Blocker | Required Follow-up |
|---|---|---|
| `<ticket>` | `<blocker>` | `<follow-up>` |

## Final Notes

`<orchestrator summary>`
