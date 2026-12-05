# Review Ledger

Run ID: `<run id>`
Project: `<project>`

## Review Summary

On light, record only the final diff review: reviewer identity/role, reviewed revision, targeted test evidence, verdict and any required fixes or missing evidence. On full, use both roles below. Previous approvals are stale when their artifact or evidence changes; record the replacement verdicts.

| Phase | Artifact | Reviewer A | Reviewer B | Final Status | Milestone Commit |
|---|---|---|---|---|---|
| Architecture | `<docs/diff>` | `<verdict>` | `<verdict>` | `<approved/blocked>` | `<sha>` |
| Tests | `<diff>` | `<verdict>` | `<verdict>` | `<approved/blocked>` | `<sha>` |
| Code | `<diff>` | `<verdict>` | `<verdict>` | `<approved/blocked>` | `<sha>` |
| Documentation | `<diff/waiver>` | `<verdict>` | `<verdict>` | `<approved/blocked>` | `<sha>` |

## Round Template

### `<phase>` Round `<n>`

Artifact reviewed: `<path/diff/report>`
Ticket IDs: `<ids>`

#### Reviewer A Contextual

Reviewer identity: `<independent agent or human>`

Verdict: `APPROVED | REQUEST_CHANGES | BLOCKED`

Critical Issues:
- ...

Important Issues:
- ...

Minor Suggestions:
- ...

Questions:
- ...

Evidence:
- ...

Required Fixes:
- ...

#### Reviewer B Fresh

Reviewer identity: `<independent agent or human>`

Verdict: `APPROVED | REQUEST_CHANGES | BLOCKED`

Critical Issues:
- ...

Important Issues:
- ...

Minor Suggestions:
- ...

Questions:
- ...

Evidence:
- ...

Required Fixes:
- ...

#### Fix / Blocker Log

Fix Agent: `<agent>`
Files changed:
- `<path>`

Issues addressed:
- `<issue>` -> `<change>`

Blockers:
- `<ticket>` -> `<reason>` -> `<status Blocked if durable>`

Commands run:
- `<command>` -> `<result>`
