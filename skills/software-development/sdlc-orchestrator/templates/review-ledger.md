# Review Ledger

Run ID: `<run id>`
Project: `<project>`

Orchestrator-owned link index. Use one row per gate round; on light index only the final diff review and repeats. Link to the round record and its accepted seat attempts without copying findings, fix notes, evidence bindings or command output. Do not provide this index to fresh reviewers.

| Gate | Scope | Round | Round record | Accepted seat attempts |
|---|---|---|---|---|
| `<canonical gate>` | `<ticket, plan, slice ID, or cumulative>` | `<n>` | `<round.md link>` | `<links to accepted assignments/attempts in the round record, or none>` |

Retain historical rows and originals. Record supersession and any content-preserving checkpoint in the round record. Plan-only approval is not RED evidence.
