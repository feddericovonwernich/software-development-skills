"""Ticket-wide rules. Pure: records and observations in, decisions out.

Some decisions rest on observations a command makes only when the decision reaches them, such as
the current product bytes or a review ledger. They take those as callables, called only on the
branch that needs them, so the command reads no more than before.
"""
from .reports import (
    blocked_fields, check_blocked_link, report_attempt_valid, report_closes, report_final, report_index_valid,
    report_link_valid, report_omits_handoff, report_owner, report_valid, require_current_blocked,
    require_owner_attempt, require_owner_ticket, ticket_owner,
)
from .objectives import (
    admit_recovery, check_continuation, check_plan_request, checkpoint_fields, close_objectives,
    current_children, decomposition_reserved, evidenced, implementation_objective,
    launched_history, milestone_plans, next_milestone, next_step, objective_decision, recheck_after,
    registered_plan, require_integration, require_same_prerequisite, require_unplanned, select_checkpoint, survives,
    validate_steps,
)
from .rework import UNKNOWN, added, authored, corrected, exhaustion_demonstrated, identity
from .units import assignment_brief, dispatch_body
from .blockage import awaited_review, bears_on_blockage, blockage_rows, check_blockable, delivery_next, waiting_objectives
from .blocked_status import (
    PREFLIGHT, STARTED, blocked_pairing, blocked_status_repair, handoff_identity, linked_handoff, paired,
    preflight_copy, recorded_pairing, replay_pairing, require_generic_report, require_no_handoff,
)
from .verification import (
    VERIFICATION_CAUSES, admit_verification, check_verification_request, require_verification, unverifiable,
    verification_route,
)
from .holds import (
    effects_unknown, hold_effects, hold_evidence_path, hold_resolution, project_holds, require_hold_authorization,
    require_new_hold, validate_hold_events,
)
from .journal import (
    LEGACY_JOURNALS, attempt_number, check_pin, handoff_digest, journal_attempt, journal_histories, legacy_journal,
    pin_appends, require_claimed_handoff, require_current_pin, require_next_attempt, require_owner_report,
    require_replacement_resume, require_same_handoff, saved_attempt,
)
from .ownership import (
    TICKET_DISPATCH, blocked_reconciliation, check_dispatch_refs, launch_claim, orchestrator,
    ownership_step, recorded_owners, recorded_ownership, require_active_ticket, require_assigned_closure, require_blocked_run,
    require_completed_report, require_current_scope, require_dispatch_identity, require_dispatch_pin,
    require_distinct_replacement, require_done_ticket, require_markdown, require_matched_blocked,
    require_no_answer_binding, require_original_owner, require_owner_dispatch,
    require_owner_process, require_pinned_ticket_dispatch, require_preserved_refs, require_reconciled_ticket,
    require_report_fields, require_resumable_status, require_ticket_owner, ticket_claim, ticket_dispatch_attempt,
    ticket_outcome_matches,
)
from .run import (
    DELIVERY_OPERATIONS, PLANNING_OPERATIONS, RECOGNIZED_OUTCOMES, accepts_outcome, assigned_attempt,
    assignment_identity, correction_scope, delivery_access, initial_ownership, owner_assigned, require_advancing,
    require_assigned_owner, require_assigned_record, require_brief_writer, require_independent,
    require_latest_assignment, require_pinned_brief, require_pinned_run, require_replacement_owner,
    require_resumable_brief, require_successor_pin, retry_findings,
)
from .transfer import (
    check_session_header, classify_writer, handoff_entry, legacy_writers, obstructed, owner_approval, owner_entry, require_returned_asks,
    require_blocked_handoff, require_historical_closure, require_scheduled_delivery, require_transferable_delivery,
    require_unchanged_request, transfer_action, writers_closed,
)
from .continuity import (
    delivery_state, offers_wakes, ticket_handoff_state, ticket_state,
)
from .coordination import (
    COORDINATION_SCHEMA, check_coordination_event, check_coordination_names, require_coordinator,
)
from .recovery import (
    NEXT_RECOVERY, RECOVERY_STEPS, SECRET_NAMES, excluded, holds_extend, recovery_authorization,
    recovery_event_valid, recovery_step, require_bound_adoption, require_initial_successor, require_new_run,
    require_orphan_pin, require_ready_successor, require_resolved_holds, require_same_retry, require_successor,
    same_planning, successor_eligible,
)
from .restart import (
    STATEMENTS, base_problem, held_restart, kept_start, names_restart, next_restart_state, require_bound_start,
    require_restart_history, require_restarted, restart_basis, restart_event_valid, standing_restart,
)
from .closure import (
    approved_matrix, check_closure_checks, check_renewal_flags, check_slice_proofs, closed, closure_failure,
    closure_manifest, closure_requirements, closure_route_mode, final_decisions, require_baseline_classification,
    require_closure_report, require_narrative, required_checks, reuses_report, verified_rounds,
)
from .checkpoint import approved_test_decisions, approved_tests, final_commit
from .upgrade import (
    check_upgrade_prompt, check_upgrade_receipt, check_upgrade_reservation, require_attachable,
    require_current_build, require_native_owner, require_original_host, require_prompt_target, require_startup_pane,
    require_upgradable_delivery, require_upgrade_host, require_upgrade_pin, require_upgraded_session,
    upgrade_action, upgrade_held, upgrade_hold, upgrade_receipt, upgrade_reservation,
)
from .publication import (
    branch_name, check_problems, content_problems, matching_pull, note_authorized, problem, publication,
    publication_overlay, pull_problems, pull_request_body, pull_request_title, require_destination,
)
from .intake_pin import awaits_intake, brief_intake, pending_intake, pinned_intake, require_pinnable, require_pinned_intake
from .decisions import (
    decision_view, decisions_text, in_force, recorded, require_closable_decisions, require_reviewed_decisions,
    require_complete_adr, require_reviewed_intake, withdrawn,
)
from .filing import (
    delivery_marker, filing_digest, filing_where, fixed_binding, held_items, issue_text, look_pin, new_look_pin, plan_filing, require_read, search_since,
)
from .leftovers import (
    check_debt_ticket, check_issue, find_leftover, is_fixed, leftover_end, leftover_goes, leftover_marker, leftover_text, leftovers,
    owner_answers, require_answered, require_by_hand, require_end, require_ends, require_finished, require_issue_chosen, require_looked, require_other_ticket, require_publishable,
    require_ruled, unfinished, was_sent, with_owner,
)
