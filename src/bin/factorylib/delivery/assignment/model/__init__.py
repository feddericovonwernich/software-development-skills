"""The Assignment's decisions. Pure: the dispatch, its ledger entry, the submitted fields and observations in; a decision out.

One module per concept. This package re-exports them, so `delivery.assignment` and its callers do not change.
"""
from .vocabulary import (
    BLOCK_DISPOSITIONS, CHECKER, COMPLETE_DISPOSITION, COMPONENTS, DISPOSITIONS, FACTORY_ORCHESTRATOR, HANDOFFS,
    HANDOFF_DISPOSITION, IMPEDIMENT_CATEGORIES, IMPEDIMENT_FIELDS, LANES, LAST_LOOK, ORCHESTRATOR_SEATS, OUTCOME_DISPOSITIONS,
    PLANNER, PLANNER_LANE, REVIEWER, REVIEW_LANES, REVIEW_MODES, REVIEW_SEATS, REVIEWER_SEATS, SAFE_STOPS, TICKET_ORCHESTRATOR, WORKER,
    WRITER_LANES, lane_seat, model_seat, process_seat,
)
from .progress import (
    approved_input_refs, approved_verdict, approved_verdicts, disposition_of, impediment_of, implementation, incomplete,
    completion_requirement, needs_change, partial_needs_check, path_unchanged, progress_decision, publication_inputs,
    require_unchanged_progress,
    snapshot_protection, stale_proof, status_of, substantiated, tracks_progress, validate_progress,
)
from .dispatch import (
    ANSWERS, CARRIED_GAPS, CHANGES, CLAIMS, GAP_REASONS, OPEN_ITEMS, PRODUCER_LANES, SHA256, artifact_roles, check_ledger_entry, evidence_roles, needs_approved_inputs, needs_approved_tests,
    require_after_prerequisites, require_after_tests, require_assignable, require_attempt, require_new_assignment,
    require_lane_inputs, require_on_route, require_registered_round, require_review_input,
)
from .launch import (
    RETIRABLE_VIOLATIONS, binds_review_token, check_dispatch_binding, check_dispatch_identity, check_launch_claim,
    check_launch_identity, check_launch_state, check_settlement, check_writer_entry, check_writer_ledger, claimed,
    competing_writer, lane_attempt, launch_identity, launch_view, needs_inactive_writer, never_launched_settlement,
    proves_never_launched, require_claimed_producer,
    require_complete_original, require_inactive_writer, require_never_launched, require_retirable, require_review_token,
)
from .executions import (
    EXECUTION_CLOSED, EXECUTION_ENVIRONMENT, EXECUTION_TERMINAL, check_closing_event, execution_binding,
    execution_closed, legacy_launch, replayed, require_active, require_coordinator, require_execution,
    require_execution_environment, require_pinned_launch, require_retirement, require_slot, require_ticket_handoff,
    require_transition, require_worktree, unmanaged_legacy,
)
from .publication import (
    OUTCOME_IDENTITY, WORKER_ENVIRONMENT, checks_bound_references, dispatch_identity, merge_identity, proof_exclusions,
    publication_writes, receipt_operation, remaining_checks, require_bound_references, require_complete_evidence,
    require_evidence_or_exception, require_producer, require_reviewer, require_worker, select_assignment,
    source_purpose, verdict_fields,
)
from .handoffs import (
    check_approval_evidence, check_evidence_list, check_evidence_reference, check_verdict, check_verdict_evidence,
    contributes, orchestrated, plan_review, require_accepted_digest, require_attestation, require_independent,
    require_latest_round, require_mutable_round, require_outcome_identity, require_outcome_status,
    require_producer_snapshot, require_production_history, require_seat, require_sha256, require_unfrozen_producer,
    requires_production_history, slice_predecessor, test_correction, writer_conflict,
)
from .continuity import (
    WAKE_STATUSES, continuation_peers, continuation_stop, published_worker, require_assigned_model, require_continuable,
    require_delivery_authority, require_interrupted, require_original_approvals, require_reconciled_owner, unattributed,
    unpublished_worker,
)
from .checks import (
    CHECK_FORMATS, RUN_CHECK, bound_tests, check_binding, check_receipt_proof, digest_of, junit_summary, named_tests,
)
from .evidence import NOT_OUTPUT, authored_twin, evidence_directory, execution_output
from .feedback import FEEDBACK_FIELDS, authorized_assignments, entry_ids, feedback_entries, sanitized
from .rulings import (
    ISSUE_FIELDS, MARKS, OPEN_STATES, RULING, STATES, UNTESTABLE, check_findings, check_gap_reasons, check_ruling, finding_ref, short_ref,
)
from .last_look import STAYS, check_last_look, owner_decides
from .ruling_record import check_ruling_record, ruling_fields
from .sheet import handoff_view, task_sheet
from .naming import coordinator_label, coordinator_name, factory_writer, owner_name, session_name
from .outgoing import credentials, outgoing_violations, workflow_violation
from .workspace import (
    RUN_EVIDENCE, checkpoint_violations, delivery_violations, in_scope, is_run_evidence, planning_violations,
    preflight_judgment, preflight_violations, scope_paths,
)
