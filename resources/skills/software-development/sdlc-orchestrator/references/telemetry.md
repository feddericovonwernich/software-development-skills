# Factory telemetry v1

Use this contract for the traced Herdr workflow. The round records, original dispatches, outcomes, verdicts and evidence remain authoritative. Telemetry must not advance a gate, replace evidence, or turn a missing observation into a verdict. Only send opaque identifiers and enum values to the metadata tool. Native OMP payload capture is a separate setting.

## Dispatch and completion

- Factory: pass `workflow_version: "sdlc-v1"`, `workflow_mode: "light"|"full"` (only if already selected), and `attempt: "1"` to `herdr_ticket_spawn`. Increment the attempt from the run brief for a replacement launch; preserve the run ID. If the ticket selects its mode after launch, pass the selected mode on its worker launches, not a guessed mode on the ticket launch.
- Ticket: pass `dispatch` and `round_record` to `herdr_spawn`. The factory derives the session's name, the assignment, role, gate, scope, attempt, model and workflow fields. A changed binding requires a new round. An ambiguous prompt is not authorization to resubmit.
- Structured review launches and continuations automatically emit the review pair from the verified round and binding. Use the returned pair ID for findings. Do not supply `review_pair_id` or `audit_manifest` or emit a manual pair.
- After checking the original outcome, call `factory_telemetry` with `kind: "handoff"` and JSON `{gate, round, assignment_id, attempt, execution_status, outcome_status}`. `execution_status` is `finished`, `failed`, or `unknown`; `outcome_status` is `complete`, `blocked`, `missing`, `invalid`, or `stale`. For accepted outcomes add `outcome_ref` (SHA-256 of original file). Optionally add `reason_code`: `worker_failed`, `ambiguous`, `missing_file`, `invalid_file`, or `stale_binding`. For review handoffs include `review_pair_id`, `review_binding_id`, and `review_mode`; add `verdict` (`approved`, `request_changes`, `blocked`) only on accepted outcomes. A failed upload is not a failed handoff and does not allow inventing a record. Replay from original evidence when available.
- For each finding from an accepted review outcome emit `kind: "finding"` with `{review_pair_id, review_binding_id, assignment_id, attempt, review_mode, finding_id, severity, evidence_ref}`. Use the verdict's severity (`critical`, `important`, `minor`, `question`); `evidence_ref` is the digest of the bound evidence or original verdict if the finding is located there. Never include finding text. The response is a stable finding record reference.
- Only after independent adjudication, emit `kind: "adjudication"` with `{review_pair_id, first_finding_ref, disposition, actionable}` and optional `second_finding_ref`. References are returned finding record IDs. Dispositions are `valid`, `duplicate`, `unsupported`; `actionable` is string `"true"` or `"false"`, and only valid findings can be actionable. A duplicate record must link two references; adjudicate the representative finding separately. Without adjudication, findings remain unverified.

Managed contextual reviews identify a series by a digest of run, ticket, gate and scope. `factory.assignment` records `session_start_mode` (`new`, `resumed` or `restarted`), host session ID and pair/binding. Resumes and replacements retain the predecessor assignment/attempt; replacements record the reason and retain only the owner decision's digest when one applies. `dispatch_turn_id` is the persisted OMP user-entry ID for the exact dispatch. For all review seats, use assignment start to terminal settlement (`assignment_settled: true`) for `elapsed_ms`, not pane shutdown or later handoff. Retained managed spans with `dispatch_turn_id` also identify historical settlement. Missing endpoints stay unknown. Settlement is not handoff validation or approval.

## Reviewer context evidence

`dispatch prepare` generates the access manifest from the assignment, lifecycle policy and current bound requirements, artifact and evidence. Check the packet for prohibited material before dispatch. Do not generate a separate source list or hashes. `factory_assignment_context` lists `review_sources` for the reviewer.

Structured fresh reviews permit exact absolute reads of verified packet files, task tracking, assignment context and verdict submission. Use `:raw` or `:N-M:raw` for omitted content, not shell, search or alternate tools. Contextual reviews retain their history. The runtime classifies direct reads using resolved paths; `deny` plus `delivered` indicates disclosure, not proof of model use. Audit coverage is partial, not a sandbox or proof of isolation: inherited and transitive content and concurrent file changes still require independent assessment.

The manifest and audit scope change at each managed assignment. Follow observation parents in the same trace back to the assignment; do not attribute native activity by process resource assignment fields, session ID alone or elapsed time. Count managed native usage or cost only for generations below an unambiguous native `AGENT` whose top-level `sessionId` matches the recorded host. Missing or conflicting links stay unknown.

## Read-only extraction

Use `/api/public/v2/observations` with `fields=core,basic,metadata`; add `usage,metrics` for cost or timing. Follow `meta.cursor` through empty pages. Filter by `resourceAttributes.langfuse.trace.metadata.factory_run_id`. For ticket identity prefer `attributes.software_factory.ticket.id`, including on ticket launches, then fall back to `resourceAttributes.langfuse.trace.metadata.ticket_id`. Don't prefilter on the resource ticket key alone if ticket launches matter. For assignment and attempt, prefer `attributes.software_factory.assignment_id` and `attributes.software_factory.attempt`, falling back to the corresponding `resourceAttributes.software_factory.*` fields on native worker observations. Resource attributes describe the emitting process, which may be the orchestrator, not the worker named by the record. Use native parent IDs where needed.

Even without `io`, metadata may contain prompt, response, or tool-argument excerpts. Process the raw response locally without displaying or saving it. Pipe each page through this projection before passing it to an agent or saving it for analysis. Set `REQUEST_CURSOR_JSON` to JSON `null` for the first page and a JSON string containing the requested cursor on later pages.

Run both the projection and report commands from the source checkout root if using the source checkout, or from `<project>/.software-factory` if using an installed copy.

```bash
jq -ce --argjson cursor "${REQUEST_CURSOR_JSON:-null}" \
  -f extensions/factory-trace/project-observations.jq
```

The projection retains opaque session IDs to detect attribution conflicts, including on descendants. It replaces malformed explicit IDs (including empty strings) with a conflict marker without retaining the original value. Missing and JSON `null` IDs remain unattributed.

Deduplicate identical `record_id`s and retain different rounds and bindings. Exclude stale verdicts from completed comparisons. Unknown usage or cost stays unknown; report gate timing separately from overlapping seat durations.

For a review comparison, add `request_cursor` to each API response (`null` for the first request, the cursor sent in the GET for later requests). Pipe one compact response per line, in request order, to `bun extensions/factory-trace/report.ts`. The report rejects gaps and nonterminal exports. Query the complete run when measuring review pairs across a time boundary; a date-filtered fragment cannot establish a missing seat.

The report scopes seat costs and audit evidence to the selected launch attempt. It keeps Langfuse pricing separate from OMP estimates; Langfuse's zero total with empty cost details is unpriced. Conflicting adjudications are excluded from incremental value.
