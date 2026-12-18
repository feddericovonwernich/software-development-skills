---
name: analyzing-factory-telemetry
description: Use when investigating what agents did in a Software Factory run, how they interacted with tools and other agents, where work stalled or retried, what outcomes were recorded, or where time and cost went.
---

# Analyzing Factory Telemetry

Use telemetry to explain behavior, not change it. It cannot authorize restarts, ticket changes, or writes to Langfuse. For workflow decisions, follow the ticket brief to its bound round, dispatch, outcome, verdict, and evidence. Telemetry corroborates; it does not approve.

## Factory CLI

`factory` means `.software-factory/bin/factory` from the project root, or `<factory-source>/src/bin/factory` from source. Put `--root ROOT` before the domain. Output is JSON `{ok, violations, judgment_required, data}`; exits: 0 no violations, 1 validation/runtime failure, 2 usage error. A clean result does not advance a gate.

```sh
factory --root "$PWD" telemetry summary --run "$RUN_ID"
factory --root "$PWD" telemetry reviews --run "$RUN_ID"
```

The CLI uses the authorized fixed local endpoint and private config at `${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/telemetry.env`; it validates config, uses read-only GETs without proxy/redirects, paginates, filters by run, then projects through the repository allowlist. Do not read/source credentials, pass them on command lines, enable verbose HTTP logging, or start/reconfigure Langfuse to bypass an access failure. Report access gaps.

For offline fixtures, add `--pages FILE`: NDJSON of raw v2 pages with `request_cursor` (`null` first; then the cursor sent). Raw pages may contain prompt, response, or tool excerpts. Keep them local and never display or hand them off; the CLI projects before reporting. Source uses `extensions/factory-trace/project-observations.jq` and `report.ts`; installed copies resolve from the factory runtime.

## Read the output

- `summary`: run timeline, managed assignment attempts, deduplicated generation usage, cost. Missing usage or pricing stays unknown (`null`); numeric zero with empty price details is unpriced.
- `reviews`: expected, completed, and adjudicated review pairs. Fetch the complete run; partial/date-filtered exports cannot establish a missing seat.
- State run, ticket, gate, assignment, attempt, revision, and denominator. Cite observation IDs or scoped originals; separate observed facts from inference. Missing fields, partial exports, and unobserved activity are unknown, not absence.
- Read launch, worker execution, and validated handoff separately. A submitted launch or finished worker is not a successful handoff. Deduplicate replayed record IDs, retain distinct rounds/attempts/bindings, and exclude stale verdicts.
- Do not sum overlapping spans as gate time. Separate gate timing from seat duration. Langfuse prices and OMP estimates are distinct; estimates are not charges.

Use evidence matched to the question: launch/worker/handoff for stalls; tool name/status and source/access metadata for activity; timestamps and generation usage for latency/cost; matched role, inputs, revision, outcome, and adjudication for second-agent value. A tool call proves neither effect nor isolation; different wording/IDs do not prove distinct value.

For attribution, follow native parent IDs. Count managed usage/cost only below an unambiguous native `AGENT` linked to the recorded host `sessionId`; conflicts stay unknown. If authorized, inspect only that assignment's `dispatch_turn_id` and turns through `session://<sessionId>`. Missing anchors/transcripts do not prove isolation.

For contextual/fresh comparisons, report expected/completed/adjudicated pairs separately. `missing` may be an explicit missing handoff or no current handoff record. Check the same attempt; absent an explicit record say “handoff not observed.” A seat finish is not approval. Keep payloads, credentials, and sensitive fields out of reports.
