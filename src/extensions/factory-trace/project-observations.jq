# Keep opaque session IDs; signal a malformed explicit value without disclosing it.
def session_id:
  if . == null then null
  elif type == "string" and test("\\A[A-Za-z0-9_-]{1,96}\\z") then .
  else "!" end;

# Claude Code's own spans (ADR-031). Langfuse counts their cache writes twice: once inside `input`, which is
# gen_ai.usage.input_tokens less the cache reads, and again as `cache_write.input_tokens`. Their estimated cost is
# Claude Code's `cost_usd`, as OMP's is omp.gen_ai.cost.estimated_usd.
def claude_code: (.metadata // {})["scope.name"] == "com.anthropic.claude_code.tracing";
def usage_total:
  (.usageDetails // {}) as $usage
  | if claude_code and ($usage.total | type) == "number" and ($usage["cache_write.input_tokens"] | type) == "number"
    then $usage.total - $usage["cache_write.input_tokens"] else $usage.total end;

if (.data | type) != "array" or (.meta | type) != "object"
  or (.meta.cursor != null and (.meta.cursor | type) != "string")
then error("Expected a paginated observations response") else
{request_cursor: $cursor, meta: {cursor: .meta.cursor},
 data: (.data | map(. as $row | {
   id, traceId, parentObservationId, type, startTime, endTime,
   sessionId: (.sessionId | session_id),
   name: (if (.name // "" | test("\\Afactory\\.(assignment|ticket|launch|handoff|review_pair|finding|adjudication|context_policy|context_access)\\z"))
          then .name else null end),
   usageDetails: {total: usage_total},
   costDetails: (if ((.costDetails // {}) | length) > 0 then {total: .totalCost} else {} end),
   totalCost,
   metadata: ((.metadata // {}) | with_entries(select(.key | test(
     "\\A(attributes\\.software_factory\\.(assignment_id|gate|round|review_pair_id|review_binding_id|workflow_version|workflow_mode|attempt|assignment_role|review_mode|review_series_id|host_session_id|dispatch_turn_id|assignment_settled|preceding_assignment_id|preceding_attempt|preceding_verdict_digest|restart_reason|restart_approval_digest|ticket\\.id|worker\\.name|record_id|execution_status|reason_code|launch_duration_ms|expected_modes|review_policy_version|outcome_status|outcome_ref|verdict|finding_id|severity|evidence_ref|first_finding_ref|second_finding_ref|disposition|actionable|context_policy_mode|session_start_mode|audit_coverage|context_policy_version|allowed_manifest_ref|channel|source_kind|source_ref|policy_decision|result)|attributes\\.(gen_ai\\.(tool\\.name|request\\.model|operation\\.name)|omp\\.gen_ai\\.(tool\\.status|cost\\.estimated_usd))|resourceAttributes\\.(langfuse\\.trace\\.metadata\\.(factory_run_id|ticket_id)|software_factory\\.(schema_version|component|assignment_id|attempt|workflow_mode|workflow_version)))\\z"
   ))))
 } + (if $row | claude_code then {harness: "claude",
   estimatedCostUsd: ($row.metadata["attributes.cost_usd"] | if type == "number" then . else null end)} else {} end)))}
end
