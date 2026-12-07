# Review Ledger

Run ID: `<run id>`
Project: `<project>`

Orchestrator-owned link index. Use one row per gate round; on light, index only the final diff review and any repeats. Link original outcomes and verdicts without copying findings, fix notes, or command output. Do not provide this index to fresh reviewers.

| Gate | Round | Reviewed content binding | Original outcomes | Current verdicts | Superseded approvals | Gate status | Milestone/checkpoint commit |
|---|---|---|---|---|---|---|---|
| `<gate>` | `<n>` | `<exact commit or scoped snapshot/diff paths + digests; evidence paths + hashes>` | `<artifact and fix outcome paths>` | `<verdict paths with identity/seat and verdict>` | `<stale approval paths + replacement round; none if applicable>` | `<open/approved/blocked>` | `<SHA or none>` |

Retain historical rows and original files. When the artifact or evidence changes, mark only dependent approvals superseded and link their replacement round.

For staged full delivery, identify `plan-only`, the slice ID, or `cumulative` alongside the gate. Keep unique rounds under the existing `tests` and `code` gates; bind each slice's exact pre-slice baseline, reviewed artifact, and run evidence. A plan-only row links approval of the plan, not RED evidence.
