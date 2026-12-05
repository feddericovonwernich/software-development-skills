# Final Verification Report

Run ID: `<run id>`
Project: `<project>`
Path: `<light | full>`
Review evidence: `<current ledger verdicts and revision>`
Durable closure decision: `<log entry reference, or none>`
Final verdict: `APPROVED | BLOCKED | CANCELLED`
Git handoff: `<repository/branch and verified revision; local-only, pushed, or PR URL>`
Planning repository handoff, if separate: `<ticket branch/revision, shared-base status, companion PR if applicable>`

## Ticket Status Updates

| Ticket ID | File | Initial Status | Final Status | Evidence |
|---|---|---|---|---|
| `<ticket>` | `<path>` | `Ready` | `Done/Blocked` | `<tests/reviews/docs>` |

## Requirement Coverage

| Requirement ID | Ticket ID | Covered? | Evidence |
|---|---|---|---|
| `REQ-001` | `<ticket>` | `yes/no` | `<test/doc/code>` |

## Milestone Commits

Record authorized commits made for this run; note checkpoints kept as evidence only, including RED when published history must stay green.

| Milestone | Commit SHA | Message |
|---|---|---|
| Start | `<sha>` | `<message>` |
| Architecture | `<sha>` | `<message>` |
| Tests | `<sha>` | `<message>` |
| Implementation | `<sha>` | `<message>` |
| Documentation | `<sha>` | `<message>` |
| Closure | `<sha>` | `<message>` |

## Commands Run

| Command | Result | Notes |
|---|---|---|
| `<command>` | `pass/fail/skipped` | `<notes>` |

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
