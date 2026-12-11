# Final Verification Report

Run ID: `<run id>`
Project: `<project>`
Path: `<light | full>`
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
