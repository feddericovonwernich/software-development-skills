# Factory telemetry v1

Use this contract for the traced Herdr workflow. The round records, original dispatches, outcomes, verdicts and evidence remain authoritative. Telemetry must not advance a gate, replace evidence, or turn a missing observation into a verdict. Only send opaque identifiers and enum values to the metadata tool. Native OMP payload capture is a separate setting.

## Dispatch and completion

- Factory: pass `workflow_version: "sdlc-v1"`, `workflow_mode: "light"|"full"` (only if already selected), and `attempt: "1"` to `herdr_ticket_spawn`. Increment the attempt from the run brief for a replacement launch; preserve the run ID. If the ticket selects its mode after launch, pass the selected mode on its worker launches, not a guessed mode on the ticket launch.
- Ticket: pass `workflow_version: "sdlc-v1"`, selected `workflow_mode`, the recorded dispatch `assignment_id`, `gate`, `round`, `assignment_role` (`planner`, `author`, `reviewer`, `fixer`, `verifier`), and `attempt` to `herdr_spawn`. `assignment_role` is separate from the Herdr tab `role`. Use string ordinals. Increase `attempt` on a confirmed retry; a changed binding requires a new round. An ambiguous prompt is not authorization to resubmit.
- For a staged plan or slice, pass the recorded `round_scope` unless the same scope is supplied as A's `review_scope`. Keep gate, round, attempt and binding values independent of file paths; round and attempt directories only locate the originals.
- Before any review seat launches, call `factory_telemetry` with `kind: "review_pair"` and JSON `{gate, round, review_binding_id, expected_modes, review_policy_version}`. Use `review_policy_version: "sdlc-v1"`. `expected_modes` is `"contextual,fresh"` for a full pair or `"independent"` for the light seat. `review_binding_id` is the lowercase SHA-256 of the exact artifact **and** evidence binding recorded in `round.md` (ordered canonical identifiers and digests; exclude contextual history). Reuse the binding and round on resume. Pass the returned pair ID and review mode to the worker and keep the same pair ID throughout the round.
- After checking the original outcome, call `factory_telemetry` with `kind: "handoff"` and JSON `{gate, round, assignment_id, attempt, execution_status, outcome_status}`. `execution_status` is `finished`, `failed`, or `unknown`; `outcome_status` is `complete`, `blocked`, `missing`, `invalid`, or `stale`. For accepted outcomes add `outcome_ref` (SHA-256 of original file). Optionally add `reason_code`: `worker_failed`, `ambiguous`, `missing_file`, `invalid_file`, or `stale_binding`. For review handoffs include `review_pair_id`, `review_binding_id`, and `review_mode`; add `verdict` (`approved`, `request_changes`, `blocked`) only on accepted outcomes. A failed upload is not a failed handoff and does not allow inventing a record. Replay from original evidence when available.
- For each finding from an accepted review outcome emit `kind: "finding"` with `{review_pair_id, review_binding_id, assignment_id, attempt, review_mode, finding_id, severity, evidence_ref}`. Use the verdict's severity (`critical`, `important`, `minor`, `question`); `evidence_ref` is the digest of the bound evidence or original verdict if the finding is located there. Never include finding text. The response is a stable finding record reference.
- Only after independent adjudication, emit `kind: "adjudication"` with `{review_pair_id, first_finding_ref, disposition, actionable}` and optional `second_finding_ref`. References are returned finding record IDs. Dispositions are `valid`, `duplicate`, `unsupported`; `actionable` is string `"true"` or `"false"`, and only valid findings can be actionable. A duplicate record must link two references; adjudicate the representative finding separately. Without adjudication, findings remain unverified.

Managed contextual reviews identify a series by a digest of run, ticket, gate and scope. `factory.assignment` records `session_start_mode` (`new`, `resumed` or `restarted`), host session ID and pair/binding. Resumes and replacements retain the predecessor assignment/attempt; replacements record the reason and retain only the owner decision's digest when one applies. `dispatch_turn_id` is the persisted OMP user-entry ID for the exact dispatch. For all review seats, use assignment start to terminal settlement (`assignment_settled: true`) for `elapsed_ms`, not pane shutdown or later handoff. Retained managed spans with `dispatch_turn_id` also identify historical settlement. Missing endpoints stay unknown. Settlement is not handoff validation or approval.

## Reviewer context evidence

For each review worker, pass `audit_manifest` as the path to a local, ignored JSON file owned by the ticket orchestrator and kept separate from the dispatch. Format: `{"version":"sdlc-v1","sources":[{"path_ref":"<64-lowercase-hex-digest>","source_kind":"current_evidence","source_ref":"<64-lowercase-hex-digest>","allowed":true}]}`. For each exact allowed or known prohibited local file, set `path_ref` to SHA-256 of its canonical absolute path with no trailing newline (`printf '%s' "$(realpath -- "$path")" | sha256sum`), and `source_ref` to the bound source digest. Do not store the raw paths or contents. Source kinds: `dispatch`, `requirements`, `current_artifact`, `current_evidence`, `lifecycle_policy`, `prior_verdict`, `review_ledger`, `fix_narrative`, `feedback`, `other`.

The runtime classifies direct local text results using OMP's resolved file and content metadata, never the requested path alone. It does not export raw paths or text. A policy `deny` is a classification, not enforcement: `deny` plus `delivered` is evidence that the tool returned prohibited text, not proof the provider used it. Failed reads, unknown results, and unobserved runtime denials are not deliveries. Audit coverage is `partial` with a parsed manifest and `unknown` without one. It does not cover shell, search, attachments, inherited context, or transitive content. Do not label an unflagged Fresh run isolated.

The manifest and audit scope change at each managed assignment. Follow observation parents in the same trace back to the assignment; do not attribute native activity by process resource assignment fields, session ID alone or elapsed time. Count managed native usage or cost only for generations below an unambiguous native `AGENT` whose top-level `sessionId` matches the recorded host. Missing or conflicting links stay unknown.

## Read-only extraction

Use `/api/public/v2/observations` with `fields=core,basic,metadata`; add `usage,metrics` for cost or timing. Follow `meta.cursor` through empty pages. Filter by `resourceAttributes.langfuse.trace.metadata.factory_run_id`. For ticket identity prefer `attributes.software_factory.ticket.id`, including on ticket launches, then fall back to `resourceAttributes.langfuse.trace.metadata.ticket_id`. Don't prefilter on the resource ticket key alone if ticket launches matter. For assignment and attempt, prefer `attributes.software_factory.assignment_id` and `attributes.software_factory.attempt`, falling back to the corresponding `resourceAttributes.software_factory.*` fields on native worker observations. Resource attributes describe the emitting process, which may be the orchestrator, not the worker named by the record. Use native parent IDs where needed.

Even without `io`, metadata may contain prompt, response, or tool-argument excerpts. Process the raw response locally without displaying or saving it. Pipe each page through this projection before passing it to an agent or saving it for analysis. Set `REQUEST_CURSOR_JSON` to JSON `null` for the first page and a JSON string containing the requested cursor on later pages.

```bash
jq -ce --argjson cursor "${REQUEST_CURSOR_JSON:-null}" '
  if (.data | type) != "array" or (.meta | type) != "object"
    or (.meta.cursor != null and (.meta.cursor | type) != "string")
  then error("Expected a paginated observations response") else
  {request_cursor: $cursor, meta: {cursor: .meta.cursor},
   data: (.data | map({
     id, traceId, parentObservationId, type, startTime, endTime,
     sessionId: (if .type == "AGENT" and (.sessionId | type) == "string" then .sessionId else null end),
     name: (if (.name // "" | test("\\Afactory\\.(assignment|ticket|launch|handoff|review_pair|finding|adjudication|context_policy|context_access)\\z"))
            then .name else null end),
     usageDetails: {total: .usageDetails.total},
     costDetails: (if ((.costDetails // {}) | length) > 0 then {total: .totalCost} else {} end),
     totalCost,
     metadata: ((.metadata // {}) | with_entries(select(.key | test(
       "\\A(attributes\\.software_factory\\.(assignment_id|gate|round|assignment_role|attempt|review_mode|review_series_id|review_pair_id|review_binding_id|host_session_id|dispatch_turn_id|assignment_settled|preceding_assignment_id|preceding_attempt|preceding_verdict_digest|restart_reason|restart_approval_digest|workflow_version|workflow_mode|ticket\\.id|worker\\.name|record_id|execution_status|reason_code|launch_duration_ms|expected_modes|review_policy_version|outcome_status|outcome_ref|verdict|finding_id|severity|evidence_ref|first_finding_ref|second_finding_ref|disposition|actionable|context_policy_mode|session_start_mode|audit_coverage|context_policy_version|allowed_manifest_ref|channel|source_kind|source_ref|policy_decision|result)|attributes\\.(gen_ai\\.(tool\\.name|request\\.model|operation\\.name)|omp\\.gen_ai\\.(tool\\.status|cost\\.estimated_usd))|resourceAttributes\\.(langfuse\\.trace\\.metadata\\.(factory_run_id|ticket_id)|software_factory\\.(schema_version|component|assignment_id|attempt|workflow_mode|workflow_version)))\\z"
     ))))
   }))}
  end
'
```

Deduplicate identical `record_id`s and retain different rounds and bindings. Exclude stale verdicts from completed comparisons. Unknown usage or cost stays unknown; report gate timing separately from overlapping seat durations.

For a review comparison, add `request_cursor` to each API response (`null` for the first request, the cursor sent in the GET for later requests). Pipe one compact response per line, in request order, to `bun extensions/factory-trace/report.ts` relative to the factory root. The report rejects gaps and nonterminal exports. Query the complete run when measuring review pairs across a time boundary; a date-filtered fragment cannot establish a missing seat.

The report scopes seat costs and audit evidence to the selected launch attempt. It keeps Langfuse pricing separate from OMP estimates; Langfuse's zero total with empty cost details is unpriced. Conflicting adjudications are excluded from incremental value.
