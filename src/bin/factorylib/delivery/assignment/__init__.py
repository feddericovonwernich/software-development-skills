"""Assignment: one unit of work for one writer, from dispatch to accepted or settled outcome.

Other packages use this API, never the modules behind it.
"""
from .model import (
    BLOCK_DISPOSITIONS, CHECKER, COMPLETE_DISPOSITION, COMPONENTS, DISPOSITIONS, EXECUTION_TERMINAL, FACTORY_ORCHESTRATOR,
    FEEDBACK_FIELDS, HANDOFF_DISPOSITION, HANDOFFS, IMPEDIMENT_CATEGORIES, IMPEDIMENT_FIELDS, LANES, LAST_LOOK, OUTCOME_DISPOSITIONS,
    OUTCOME_IDENTITY, PLANNER, PLANNER_LANE, PRODUCER_LANES, RETIRABLE_VIOLATIONS, REVIEW_LANES, REVIEW_MODES, REVIEW_SEATS,
    REVIEWER, REVIEWER_SEATS, SAFE_STOPS, SHA256, TICKET_ORCHESTRATOR, WORKER, WRITER_LANES, lane_seat, model_seat, process_seat,
    completion_requirement, disposition_of, implementation, incomplete, needs_change, partial_needs_check, progress_decision, stale_proof,
    substantiated,
    validate_progress,
    # Progress
    approved_input_refs, approved_verdict, approved_verdicts, path_unchanged, publication_inputs,
    require_unchanged_progress, snapshot_protection, status_of, tracks_progress,
    # Dispatch preparation, launch claims and settlement
    binds_review_token, check_dispatch_binding, check_dispatch_identity, check_launch_claim, check_launch_identity,
    check_launch_state, check_ledger_entry, check_settlement, check_writer_entry, check_writer_ledger, claimed,
    artifact_roles, competing_writer, evidence_roles, lane_attempt, launch_identity, launch_view, needs_approved_inputs, needs_approved_tests,
    needs_inactive_writer, require_after_prerequisites, require_after_tests, require_assignable, require_attempt,
    never_launched_settlement, proves_never_launched, require_claimed_producer, require_complete_original,
    require_inactive_writer, require_never_launched,
    ANSWERS, CARRIED_GAPS, CHANGES, CLAIMS, GAP_REASONS, OPEN_ITEMS, require_lane_inputs,
    require_new_assignment, require_on_route, require_registered_round, require_retirable, require_review_input,
    require_review_token,
    # Writer executions
    check_closing_event, execution_binding, legacy_launch, execution_closed, replayed, require_active, require_coordinator,
    require_execution, require_execution_environment, require_pinned_launch, require_retirement, require_slot,
    require_ticket_handoff, require_transition, require_worktree, unmanaged_legacy,
    # Publication and submission
    checks_bound_references, dispatch_identity, merge_identity, proof_exclusions, publication_writes,
    receipt_operation, remaining_checks, require_bound_references, require_complete_evidence,
    require_evidence_or_exception, require_producer, require_reviewer, require_worker, select_assignment,
    source_purpose, verdict_fields,
    # Handoffs and evidence
    check_approval_evidence, check_evidence_list, check_evidence_reference, check_verdict, check_verdict_evidence,
    contributes, plan_review, require_accepted_digest, require_attestation,
    orchestrated, require_independent, require_latest_round, require_mutable_round, require_outcome_identity,
    require_outcome_status, require_production_history, require_producer_snapshot, require_seat, require_sha256,
    require_unfrozen_producer, requires_production_history, slice_predecessor, test_correction,
    writer_conflict,
    # Continuity of interrupted workers
    WAKE_STATUSES, continuation_peers, continuation_stop, published_worker, require_assigned_model,
    require_continuable, require_delivery_authority, require_interrupted, require_original_approvals,
    require_reconciled_owner, unattributed, unpublished_worker,
    # Observed checks (ADR-023)
    CHECK_FORMATS, RUN_CHECK, bound_tests, check_binding, check_receipt_proof, digest_of, junit_summary, named_tests,
    # Execution output (ADR-025)
    NOT_OUTPUT, authored_twin, evidence_directory, execution_output,
    # Feedback
    authorized_assignments, entry_ids, feedback_entries, sanitized,
    # What agents read (ADR-050)
    handoff_view, task_sheet,
    # Findings and rulings of a checked round (ADR-051)
    ISSUE_FIELDS, MARKS, OPEN_STATES, RULING, STATES, UNTESTABLE, check_findings, check_gap_reasons, check_ruling,
    check_ruling_record, finding_ref, ruling_fields, short_ref,
    # The last look at what the reviews left open (ADR-052)
    STAYS, check_last_look, owner_decides,
    # Session names (ADR-044)
    coordinator_label, coordinator_name, factory_writer, owner_name, session_name,
)
from .records import (
    CHECK_RECEIPT, CHECK_RECEIPT_FIELDS, check_receipt_path, check_receipt_sequences, check_receipt_text,
    read_check_receipt,
    CONTINUITY_MARKER, EXECUTION_EVENT, LAUNCH_CLAIM, LAUNCH_HOST, OUTCOME, RECEIPT, RECORD_NAMES, REVIEW_HOST,
    REVIEW_SETTLEMENT, SETTLEMENT, VERDICT,
    parse_continuation, parse_execution_event, parse_launch_claim, parse_launch_host, parse_upgrade_record,
    read_dispatch, read_feedback, read_outcome, read_settlement, read_validation,
)
from .model import (
    checkpoint_violations, credentials, delivery_violations, in_scope, is_run_evidence, outgoing_violations,
    planning_violations, preflight_judgment, preflight_violations, scope_paths, workflow_violation,
)
